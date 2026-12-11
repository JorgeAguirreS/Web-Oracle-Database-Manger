import logging
import re

import oracledb

logger = logging.getLogger("oracle_manager")


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status = status
        self.code = code
        self.message = message
        super().__init__(message)


def session_error():
    return AppError(401, "session_expired", "Your session has ended. Please connect again.")


def oracle_error(exc: oracledb.Error, *, login=False):
    detail = exc.args[0] if exc.args else None
    code = getattr(detail, "full_code", "")
    # Never log driver messages: they can include SQL, hosts, or supplied credentials.
    safe_code = code if re.fullmatch(r"(?:ORA|DPY|DPI)-\d+", code) else "unknown"
    logger.warning("Oracle operation failed (%s)", safe_code)
    if login and code in {"ORA-01017", "ORA-28000", "ORA-28001", "ORA-01045", "DPY-4001"}:
        return AppError(
            401,
            "authentication_failed",
            "Oracle authentication failed. Check your credentials and account access.",
        )
    if code == "ORA-01031":
        return AppError(
            403,
            "permission_denied",
            "Your Oracle account does not have permission for this operation.",
        )
    if not login and code in {"ORA-00942", "ORA-04043", "ORA-08103", "ORA-00904"}:
        return AppError(
            404,
            "table_changed",
            "The table is unavailable or its structure changed. Refresh the table list.",
        )
    if code in {"ORA-01013", "DPY-4024"}:
        return AppError(
            504, "query_timeout", "The database operation timed out. Please connect again."
        )
    if login:
        return AppError(
            503,
            "database_unavailable",
            "Unable to connect to the configured Oracle service. Check the service or SSH tunnel.",
        )
    if code in {
        "DPY-1001",
        "DPY-4011",
        "ORA-03113",
        "ORA-03114",
        "ORA-03135",
        "ORA-01012",
        "ORA-02396",
    }:
        return session_error()
    return AppError(
        502,
        "database_error",
        "Oracle could not complete the request. Refresh or reconnect and try again.",
    )
