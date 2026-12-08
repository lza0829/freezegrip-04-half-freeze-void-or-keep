from __future__ import annotations
import os
from pathlib import Path

PROJECT_NAME = "冻组"

# 仓库根目录（backend/app/config.py -> parents[2]）。
REPO_ROOT = Path(__file__).resolve().parents[2]

DB_PATH = Path(os.environ.get("FREEZEGRIP_DB", "data/freezegrip.db"))

# 断会话恢复的两档落点：回未冻 -> void 口；留半截裂缝 -> crack 口。
# 两个目录必须互斥使用：同一次半截尝试只许落其中一处，不许串档。
HALF_VOID_DIR = Path(
    os.environ.get("HALF_FRZ_VOID_DIR", str(REPO_ROOT / "half_frz_void"))
)
HALF_CRACK_DIR = Path(
    os.environ.get("HALF_FRZ_CRACK_DIR", str(REPO_ROOT / "half_frz_crack"))
)

# 前端会话心跳超时秒数：超过该时长没有心跳且未显式断连的 confirming 尝试，
# 由「重连恢复」扫成孤儿并按尝试发起时快照的听法档位了结。
HALF_HEARTBEAT_TTL = float(os.environ.get("HALF_HEARTBEAT_TTL", "8"))

# 验收脚本专用钩子：允许断连接口带 delay_ms 制造「断连请求未返回时另一线程提交」。
HALF_TEST_HOOKS = os.environ.get("HALF_TEST_HOOKS", "0") == "1"

# 二次确认条上的半截冻号，按进程组稳定映射（口对调甲乙时号必须对调）。
HALF_TOKEN_BY_GROUP = {
    "grp-alpha": "half-frz-jia",
    "grp-beta": "half-frz-yi",
}
HALF_TOKEN_PREFIX = "half-frz"


def half_token_for(group_id: str, group_name: str = "") -> str:
    if group_id in HALF_TOKEN_BY_GROUP:
        return HALF_TOKEN_BY_GROUP[group_id]
    # 兜底：从组号/组名取稳定后缀，保证同组永远同号、异组不撞号。
    raw = group_id or group_name or "grp"
    suffix = "".join(ch for ch in raw.lower() if ch.isalnum())[-12:] or "grp"
    return f"{HALF_TOKEN_PREFIX}-{suffix}"
