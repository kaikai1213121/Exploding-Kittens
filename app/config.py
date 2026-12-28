"""全局运行配置。所有可调参数集中于此。"""
import os

# 对外暴露端口（约束 1234）
PORT = int(os.getenv("PORT", "1234"))

# 各类超时时长（秒）
ACTION_TIMEOUT = float(os.getenv("ACTION_TIMEOUT", "10"))   # 行动回合
DEFUSE_TIMEOUT = float(os.getenv("DEFUSE_TIMEOUT", "10"))   # 拆除判定
DEMAND_TIMEOUT = float(os.getenv("DEMAND_TIMEOUT", "10"))   # 索要赠牌
LOBBY_OFFLINE_GRACE = float(os.getenv("LOBBY_OFFLINE_GRACE", "25"))  # 大厅掉线宽限时长（秒）

MIN_PLAYERS = 2
MAX_PLAYERS = 6

# 开局每人发放的拆除牌数量
DEFUSE_PER_PLAYER = 1