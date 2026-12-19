import io
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx

from .common import Observation, number, request

REPO = "https://huggingface.co"
DATASET = "irlspbru/RFSD"
PART = re.compile(r"RFSD/year=(\d{4})/[^/]+\.parquet")
METRICS = {
    "line_2110": ("revenue", "Выручка"), "line_2400": ("net_profit", "Чистая прибыль"),
    "line_1600": ("assets", "Активы"), "line_1300": ("equity", "Капитал и резервы"),
    "line_2120": ("cost_of_sales", "Себестоимость продаж"),
    "line_2200": ("operating_profit", "Прибыль от продаж"),
    "line_4400": ("cash_flow", "Чистый денежный поток"),
    "line_4100": ("cash_operating", "Денежный поток от текущих операций"),
    "line_4200": ("cash_investing", "Денежный поток от инвестиционных операций"),
    "line_4300": ("cash_financing", "Денежный поток от финансовых операций"),
}


class RangeReader(io.RawIOBase):
    """Read only requested Parquet byte ranges and reject whole-file HTTP responses."""
    def __init__(self, client, url):
        super().__init__()
        self.client, self.url, self.pos = client, url, 0
        self.buffer = None
        response = client.head(url, follow_redirects=False)
        if response.status_code not in (200, 302, 307):
            response.raise_for_status()
        self.size = int(response.headers.get("x-linked-size") or response.headers["content-length"])

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = base + offset
        if self.pos < 0:
            raise ValueError("Invalid Parquet seek")
        return self.pos

    def read(self, size=-1):
        stop = self.size if size < 0 else min(self.size, self.pos + size)
        if stop <= self.pos:
            return b""
        start = self.pos
        if self.buffer is not None:
            offset, data = self.buffer
            if offset <= start and stop <= offset + len(data):
                self.pos = stop
                return data[start - offset:stop - offset]
        content = self.read_range(start, stop)
        self.pos = stop
        return content

    def read_range(self, start, stop):
        byte_range = f"{start}-{stop - 1}"
        # Distinct redirect/cache keys preserve Range on the Xet CDN.
        url = f"{self.url}?download=true&ffs_range={byte_range}"
        for attempt in range(3):
            try:
                with self.client.stream("GET", url, headers={"Range": f"bytes={byte_range}"}) as response:
                    response.raise_for_status()
                    if response.status_code != 206 or response.headers.get("content-range") != f"bytes {byte_range}/{self.size}":
                        raise ValueError("RFSD CDN did not honor the requested Parquet byte range")
                    content = response.read()
                if len(content) != stop - start:
                    raise ValueError("Truncated RFSD Parquet byte range")
                return content
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                if attempt == 2 or isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 429:
                    raise
                from time import sleep
                sleep(2 ** attempt)
        raise AssertionError("Range retries exhausted")


def files(client, start, end):
    manifest = request(client, "GET", f"{REPO}/api/datasets/{DATASET}").json()
    current = os.getenv("RFSD_REVISION") or manifest["sha"]
    if current != manifest["sha"]:
        manifest = request(client, "GET", f"{REPO}/api/datasets/{DATASET}/revision/{current}").json()
        current = manifest["sha"]
    paths = [(int(match[1]), item["rfilename"]) for item in manifest["siblings"]
             if (match := PART.fullmatch(item["rfilename"])) and start <= date(int(match[1]), 12, 31) <= end]
    if not paths:
        raise ValueError("В метаданных RFSD нет годовых разделов за указанный период")
    return current, sorted(paths)


def read_partition(client, revision, year, path, companies):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    by_inn = {c["inn"]: c["company_id"] for c in companies}
    selected_inns = pa.array(list(by_inn), type=pa.string())
    seen = {}
    with RangeReader(client, f"{REPO}/datasets/{DATASET}/resolve/{revision}/{path}") as stream:
        parquet = pq.ParquetFile(stream)
        columns = set(parquet.schema_arrow.names)
        if not {"inn", "filed", "imputed"} <= columns or not set(METRICS) & columns:
            raise ValueError("Неизвестная схема финансовых показателей RFSD")
        metrics = [code for code in METRICS if code in columns]
        inn_col = parquet.schema.names.index("inn")
        flags = ["inn", "filed", "imputed"]
        indexes = []
        for index in range(parquet.num_row_groups):
            stats = parquet.metadata.row_group(index).column(inn_col).statistics
            if not stats or not stats.has_min_max or any(stats.min <= inn <= stats.max for inn in by_inn):
                indexes.append(index)

        def consume(index):
            candidates = parquet.read_row_group(index, columns=flags, use_threads=False)
            mask = pc.and_kleene(pc.is_in(candidates["inn"], value_set=selected_inns),
                                 pc.and_kleene(pc.equal(candidates["filed"], 1), pc.equal(candidates["imputed"], 0)))
            if not pc.any(mask).as_py():
                return
            for batch in parquet.iter_batches(row_groups=[index], columns=[*flags, *metrics], batch_size=4096):
                matching = batch.filter(pc.is_in(batch.column("inn"), value_set=selected_inns))
                for row in matching.to_pylist():
                    if row["filed"] != 1 or row["imputed"] != 0:
                        continue
                    inn = row["inn"]
                    for code in metrics:
                        if (value := number(row[code])) is None:
                            continue
                        key = (inn, code)
                        if key in seen and seen[key] != value:
                            raise ValueError(f"Противоречащие строки RFSD для ИНН {inn}, {year}, {code}")
                        seen[key] = value

        if len(indexes) < 24:
            for index in indexes:
                consume(index)
        else:
            # Fetch each selected group's projected column span once and overlap the HTTP requests.
            selected_columns = [parquet.schema.names.index(name) for name in [*flags, *metrics]]

            def fetch_group(index):
                group = parquet.metadata.row_group(index)
                chunks = [group.column(column) for column in selected_columns]
                spans = [(chunk.dictionary_page_offset or chunk.data_page_offset, chunk.total_compressed_size)
                         for chunk in chunks]
                start = min(offset for offset, _ in spans)
                stop = max(offset + size for offset, size in spans)
                return start, stream.read_range(start, stop)

            with ThreadPoolExecutor(max_workers=8) as pool:
                for offset in range(0, len(indexes), 16):
                    chunk = indexes[offset:offset + 16]
                    for index, buffer in zip(chunk, pool.map(fetch_group, chunk)):
                        stream.buffer = buffer
                        consume(index)
            stream.buffer = None
    return [
        Observation(metric, label, "RUB", "financial", "year", inn, date(year, 12, 31), value * 1000,
                    by_inn[inn], date(year, 1, 1))
        for (inn, code), value in seen.items() for metric, label in (METRICS[code],)
    ]
