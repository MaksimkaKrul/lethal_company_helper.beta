import logging
import time
from rooms.services import RoomService
from .validators import is_valid_ws_payload, validate_quotas_payload, validate_museum_payload
from .rate_limit import room_update_limiter, emoji_update_limiter, mod_event_limiter

logger = logging.getLogger(__name__)


class MessageHandlerRegistry:
    def __init__(self):
        self._handlers = {}

    def register(self, msg_type, handler):
        self._handlers[msg_type] = handler

    async def dispatch(self, consumer, data):
        if not isinstance(data, dict):
            return

        msg_type = data.get("type")
        handler = self._handlers.get(msg_type)

        if handler:
            await handler(consumer, data)
        elif not getattr(consumer, "is_mod", False):
            await consumer.channel_layer.group_send(
                consumer.room_group,
                {"type": "room_message", "payload": data},
            )


async def _broadcast_quotas(consumer, quotas):
    await consumer.channel_layer.group_send(
        consumer.room_group,
        {
            "type": "room_message",
            "payload": {
                "type": "UPDATE_QUOTAS",
                "content": quotas,
            },
        },
    )


def _can_process_mod_event(consumer, data):
    if not getattr(consumer, "is_mod", False):
        return False

    rate_key = f"mod:room:{consumer.room_id}"
    if not mod_event_limiter.is_allowed(rate_key):
        return False

    payload_data = data.get("data")
    if payload_data is not None and not is_valid_ws_payload(payload_data):
        return False

    return True


async def handle_ping(consumer, data):
    now = time.time()
    last_ping = getattr(consumer, "_last_ping_time", 0)
    if now - last_ping < 5:
        return
    consumer._last_ping_time = now
    await consumer.send(text_data='{"type": "PONG"}')


async def handle_update_quotas(consumer, data):
    if getattr(consumer, "is_mod", False):
        return

    content = data.get("content")
    if not validate_quotas_payload(content):
        return

    is_allowed = await RoomService.is_user_in_room(consumer.room_id, consumer.user.id)
    if not is_allowed:
        return

    rate_key = f"{consumer.user.id}:room:{consumer.room_id}:quotas"
    if not room_update_limiter.is_allowed(rate_key):
        return

    await RoomService.save_room_data(consumer.room_id, quotas=content)
    await consumer.channel_layer.group_send(
        consumer.room_group, {"type": "room_message", "payload": data}
    )


async def handle_update_museum(consumer, data):
    if getattr(consumer, "is_mod", False):
        return

    content = data.get("content")
    if not validate_museum_payload(content):
        return

    is_allowed = await RoomService.is_user_in_room(consumer.room_id, consumer.user.id)
    if not is_allowed:
        return

    rate_key = f"{consumer.user.id}:room:{consumer.room_id}:museum"
    if not room_update_limiter.is_allowed(rate_key):
        return

    await RoomService.save_room_data(consumer.room_id, museum=content)
    await consumer.channel_layer.group_send(
        consumer.room_group, {"type": "room_message", "payload": data}
    )


async def handle_set_emoji(consumer, data):
    if getattr(consumer, "is_mod", False):
        return

    emoji = data.get("emoji")
    if not emoji or not isinstance(emoji, str) or len(emoji) > 10:
        return

    rate_key = f"{consumer.user.id}:emoji"
    if not emoji_update_limiter.is_allowed(rate_key):
        return

    if consumer.user.is_authenticated:
        await RoomService.update_user_emoji(consumer.user.id, emoji)
        await consumer.broadcast_player_list()


async def handle_mod_client_hello(consumer, data):
    if not _can_process_mod_event(consumer, data):
        return

    payload_data = data.get("data") or {}
    nick = str(payload_data.get("playerNick") or data.get("playerNick") or "Host")[:50]
    consumer.mod_nick = nick
    logger.info(f"Mod linked to room {consumer.room_id} as {nick}")


async def handle_mod_day_completed(consumer, data):
    if not _can_process_mod_event(consumer, data):
        return

    payload_data = data.get("data")
    if not isinstance(payload_data, dict):
        return

    updated_quotas = await RoomService.apply_mod_day_completed(consumer.room_id, payload_data)
    if updated_quotas is not None:
        await _broadcast_quotas(consumer, updated_quotas)


async def handle_mod_quota_updated(consumer, data):
    if not _can_process_mod_event(consumer, data):
        return

    payload_data = data.get("data")
    if not isinstance(payload_data, dict):
        return

    updated_quotas = await RoomService.apply_mod_quota_updated(consumer.room_id, payload_data)
    if updated_quotas is not None:
        await _broadcast_quotas(consumer, updated_quotas)


async def handle_mod_loot_sold(consumer, data):
    if not _can_process_mod_event(consumer, data):
        return
    return


async def handle_mod_run_reset(consumer, data):
    if not _can_process_mod_event(consumer, data):
        return

    updated_quotas = await RoomService.reset_room_quotas(consumer.room_id)
    if updated_quotas is not None:
        await _broadcast_quotas(consumer, updated_quotas)


message_registry = MessageHandlerRegistry()
message_registry.register("PING", handle_ping)
message_registry.register("UPDATE_QUOTAS", handle_update_quotas)
message_registry.register("UPDATE_MUSEUM", handle_update_museum)
message_registry.register("SET_EMOJI", handle_set_emoji)

message_registry.register("client_hello", handle_mod_client_hello)
message_registry.register("day_completed", handle_mod_day_completed)
message_registry.register("quota_updated", handle_mod_quota_updated)
message_registry.register("loot_sold", handle_mod_loot_sold)
message_registry.register("run_reset", handle_mod_run_reset)