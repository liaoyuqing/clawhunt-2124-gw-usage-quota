"""数据库引擎与会话工厂。

连接串只从环境变量读取（见 app.config.Settings）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(database_url: str) -> Engine:
    """按连接串创建引擎；SQLite 走 check_same_thread=False 以便 TestClient 使用。"""
    kwargs: dict[str, Any] = {"future": True, "pool_pre_ping": True}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(database_url, **kwargs)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """返回会话工厂（expire_on_commit=False，便于在响应构造期继续访问对象）。"""
    return sessionmaker(bind=engine, expire_on_commit=False, class_=Session)