"""慢查询日志（2026-11-23 后端审计 P2-2）。

审计发现：`agent_v2_events` 98,590 行、`agent.sqlite3` 392MB，但没有任何 SQL 耗时埋点。
线上变慢时只能猜是「数据库慢」还是「Python 慢」。

这条门禁钉住「慢 SQL 能看见」：超过阈值的语句用 WARNING 记一条，
带耗时与截断后的 SQL（不记参数值 —— 可能含作者正文）。
"""

from __future__ import annotations

import logging
import sqlite3

import pytest

from backend.agent_database import timed_connection


def test_fast_query_is_not_warned(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.slow_query")
    connection = sqlite3.connect(":memory:")
    try:
        with timed_connection(connection, slow_ms=1000) as wrapped:
            wrapped.execute("SELECT 1").fetchall()
    finally:
        connection.close()

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings == [], f"快查询不该有 WARNING：{[r.getMessage() for r in warnings]}"


def test_slow_query_is_warned_with_its_duration(caplog):
    caplog.set_level(logging.INFO, logger="uvicorn.error.slow_query")
    connection = sqlite3.connect(":memory:")
    try:
        with timed_connection(connection, slow_ms=0) as wrapped:
            wrapped.execute("SELECT 1").fetchall()
    finally:
        connection.close()

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings, "慢查询没有 WARNING"
    message = warnings[-1].getMessage()
    assert "ms" in message
    assert "SELECT" in message


def test_the_log_does_not_include_bound_values(caplog):
    """参数值可能含作者正文，只记语句形状。"""
    caplog.set_level(logging.INFO, logger="uvicorn.error.slow_query")
    connection = sqlite3.connect(":memory:")
    try:
        connection.execute("CREATE TABLE t (x TEXT)")
        with timed_connection(connection, slow_ms=0) as wrapped:
            wrapped.execute("SELECT * FROM t WHERE x = ?", ("作者的秘密正文",)).fetchall()
    finally:
        connection.close()

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings
    assert "作者的秘密正文" not in warnings[-1].getMessage()


def test_the_wrapper_returns_the_same_rows():
    """只观察，不改写结果。"""
    connection = sqlite3.connect(":memory:")
    try:
        with timed_connection(connection, slow_ms=1000) as wrapped:
            rows = wrapped.execute("SELECT 1 AS n").fetchall()
    finally:
        connection.close()
    assert rows == [(1,)]
