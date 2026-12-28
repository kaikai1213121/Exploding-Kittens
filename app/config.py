"""全局运行配置。所有可调参数集中于此。"""
import os

# 对外暴露端口（约束 6666）
PORT = int(os.getenv("PORT", "6666"))

# 各类超时时长（秒）
ACTION_TIMEOUT = float(os.getenv("ACTION_TIMEOUT", "10"))   # 行动回合
DEFUSE_TIMEOUT = float(os.getenv("DEFUSE_TIMEOUT", "10"))   # 拆除判定
DEMAND_TIMEOUT = float(os.getenv("DEMAND_TIMEOUT", "10"))   # 索要赠牌

MIN_PLAYERS = 2
MAX_PLAYERS = 6

# 开局每人发放的拆除牌数量
DEFUSE_PER_PLAYER = 1