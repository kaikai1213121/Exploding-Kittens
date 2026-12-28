"""WebSocket 消息类型常量与统一消息构造。"""

# ---- 客户端 → 服务端 ----
C_RECONNECT = "reconnect"
C_CREATE_ROOM = "create_room"
C_JOIN_ROOM = "join_room"
C_START_GAME = "start_game"
C_DRAW = "draw"
C_PLAY_CARD = "play_card"
C_CHOOSE_TARGET = "choose_target"
C_GIVE_CARD = "give_card"
C_DEFUSE_PLACE = "defuse_place"

# ---- 服务端 → 客户端 ----
S_JOINED = "joined"
S_ROOM_STATE = "room_state"
S_GAME_START = "game_start"
S_YOUR_HAND = "your_hand"
S_TURN_START = "turn_start"
S_DRAW_RESULT = "draw_result"
S_BOMB_ALERT = "bomb_alert"
S_BOMB_DRAWN = "bomb_drawn"
S_DEFUSE_REQUIRED = "defuse_required"
S_PLAYER_OUT = "player_out"
S_CARD_PLAYED = "card_played"
S_DISCARD_UPDATE = "discard_update"
S_PEEK_RESULT = "peek_result"
S_PREDICT_RESULT = "predict_result"
S_DECK_SHUFFLED = "deck_shuffled"
S_GIFT_PROMPT = "gift_prompt"
S_GIFT_RESULT = "gift_result"
S_TARGET_REQUIRED = "target_required"
S_GAME_OVER = "game_over"
S_ERROR = "error"


def evt(msg_type: str, data: dict) -> dict:
    """统一消息格式。"""
    return {"type": msg_type, "data": data}