from dataclasses import dataclass


MAX_FAILURES_PER_RUN = 2


@dataclass
class DataSourceStatus:
    success_count: int = 0
    failure_count: int = 0
    last_error: str = ""


DATA_SOURCE_STATUS: dict[str, DataSourceStatus] = {}


def record_success(source_name: str):
    status = DATA_SOURCE_STATUS.setdefault(source_name, DataSourceStatus())
    status.success_count += 1
    status.last_error = ""


def record_failure(source_name: str, error: Exception):
    status = DATA_SOURCE_STATUS.setdefault(source_name, DataSourceStatus())
    status.failure_count += 1
    status.last_error = str(error)


def should_skip(source_name: str) -> bool:
    status = DATA_SOURCE_STATUS.setdefault(source_name, DataSourceStatus())
    return status.failure_count >= MAX_FAILURES_PER_RUN
