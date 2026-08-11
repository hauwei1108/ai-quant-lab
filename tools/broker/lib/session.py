"""Broker Tool 的 Shioaji session lifecycle。

此處只負責 SDK 載入、登入、回傳帳戶與保證登出；正式／模擬模式由不同
入口明確指定。錯誤保留原始例外供 CLI 做既有的安全分類，但不把第三方
原始訊息輸出給使用者。
"""

from __future__ import annotations

import contextlib
import io
import re
from contextlib import contextmanager
from typing import Any, Iterator


class BrokerSessionError(Exception):
    """外部 session 建立失敗，交由 CLI 契約層分類。"""

    def __init__(self, cause: Exception, *, simulation: bool) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.simulation = simulation


def login_arguments(
    sdk: Any,
    api_key: str,
    secret_key: str,
    *,
    fetch_contract: bool,
) -> dict[str, object]:
    """Build login kwargs across the Shioaji 1.2 and 1.7 contracts."""

    arguments: dict[str, object] = {
        "api_key": api_key,
        "secret_key": secret_key,
        "subscribe_trade": False,
        "receive_window": 30000,
    }
    match = re.match(r"^(\d+)\.(\d+)", str(getattr(sdk, "__version__", "")))
    if match is None or (int(match.group(1)), int(match.group(2))) < (1, 7):
        arguments["fetch_contract"] = fetch_contract
    return arguments


def import_shioaji() -> Any:
    """靜默載入 Shioaji，並移除可選 loguru handler。"""

    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            import shioaji as sj

            try:
                from loguru import logger

                logger.remove()
            except (ImportError, ValueError):
                pass
        return sj
    except ImportError as exc:
        raise BrokerSessionError(exc, simulation=False) from exc


@contextmanager
def production_session(
    sdk: Any,
    api_key: str,
    secret_key: str,
) -> Iterator[tuple[Any, list[Any], str]]:
    """建立 simulation=False 的 production read-only session。"""

    api = None
    output = io.StringIO()
    try:
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                api = sdk.Shioaji(simulation=False)
                accounts = api.login(
                    **login_arguments(
                        sdk,
                        api_key,
                        secret_key,
                        fetch_contract=False,
                    )
                )
        except Exception as exc:
            raise BrokerSessionError(exc, simulation=False) from exc
        yield api, list(accounts or []), str(getattr(sdk, "__version__", "unknown"))
    finally:
        if api is not None:
            with contextlib.suppress(Exception):
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    api.logout()


@contextmanager
def simulation_session(
    sdk: Any,
    api_key: str,
    secret_key: str,
    *,
    fetch_contract: bool,
) -> Iterator[tuple[Any, Any, list[Any], str]]:
    """建立 simulation=True 的短暫連線；不接受正式環境切換參數。"""

    api = None
    output = io.StringIO()
    version = str(getattr(sdk, "__version__", "unknown"))
    try:
        try:
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                api = sdk.Shioaji(simulation=True)
                accounts = api.login(
                    **login_arguments(
                        sdk,
                        api_key,
                        secret_key,
                        fetch_contract=fetch_contract,
                    )
                )
        except Exception as exc:
            raise BrokerSessionError(exc, simulation=True) from exc
        yield api, sdk, list(accounts or []), version
    finally:
        if api is not None:
            with contextlib.suppress(Exception):
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    api.logout()
