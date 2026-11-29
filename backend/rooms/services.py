import logging
import re
from copy import deepcopy
from django.core.signing import BadSignature, Signer
from django.utils import timezone
from django.db import transaction, IntegrityError
from channels.db import database_sync_to_async
from .models import Room
from .exceptions import RoomNotFound, RoomConflictError, RoomValidationError, RoomInternalError

logger = logging.getLogger(__name__)

ALLOWED_MOONS = {
    "Experimentation", "Assurance", "Vow", "Offense", "March", "Adamance",
    "Rend", "Dine", "Titan", "Artifice", "Liquidation", "Embrion",
}
ALLOWED_WEATHERS = {"Clear", "Rainy", "Stormy", "Foggy", "Flooded", "Eclipsed"}
MOD_TOKEN_SALT = "room-mod-link"
MAX_QUOTA_ROWS = 30


def create_empty_quota(quota_id, quota_value=""):
    return {
        "id": quota_id,
        "quota": quota_value,
        "sold": 0,
        "day1": {"moon": "Experimentation", "weather": "Clear", "collected": 0},
        "day2": {"moon": "Experimentation", "weather": "Clear", "collected": 0},
        "day3": {"moon": "Experimentation", "weather": "Clear", "collected": 0},
    }


def _normalize_moon(raw_moon):
    cleaned = re.sub(r"^\d+\s+", "", str(raw_moon or "").strip()).strip()
    if cleaned in ALLOWED_MOONS:
        return cleaned
    return "Experimentation"


def _normalize_weather(raw_weather):
    value = str(raw_weather or "").strip()
    if value in ("", "None", "DustClouds"):
        return "Clear"
    if value in ALLOWED_WEATHERS:
        return value
    return "Clear"


def _to_non_negative_int(value, default=0):
    try:
        parsed = int(float(value))
        return max(0, parsed)
    except (TypeError, ValueError):
        return default


def _ensure_quota_rows(existing_quotas, target_quota_number):
    quotas = deepcopy(existing_quotas) if isinstance(existing_quotas, list) else []
    if not quotas:
        quotas = [create_empty_quota(1, 130)]

    while len(quotas) < target_quota_number:
        next_id = len(quotas) + 1
        quotas.append(create_empty_quota(next_id, ""))

    for idx, row in enumerate(quotas):
        if not isinstance(row, dict):
            quotas[idx] = create_empty_quota(idx + 1, 130 if idx == 0 else "")
        elif row.get("id") is None:
            row["id"] = idx + 1

    return quotas


class RoomService:
    ALLOWED_VERSIONS = {"v40", "v45", "v49", "v50", "v56", "v62", "v64", "v69", "v72", "v73", "v81"}
    CODE_REGEX = re.compile(r"^[A-Z0-9]{1,10}$")

    @staticmethod
    def generate_mod_token(room):
        signer = Signer(salt=MOD_TOKEN_SALT)
        return signer.sign(f"{room.id}:{room.code}")

    @staticmethod
    def _parse_mod_token(token):
        raw_token = str(token or "").strip()
        if not raw_token:
            raise RoomValidationError("Mod token is required.")

        signer = Signer(salt=MOD_TOKEN_SALT)
        try:
            unsigned = signer.unsign(raw_token)
            room_id_str, code = unsigned.split(":", 1)
            room_id = int(room_id_str)
        except (BadSignature, ValueError):
            raise RoomValidationError("Invalid mod token.")

        return room_id, code

    @staticmethod
    def get_room_by_mod_token(token):
        room_id, code = RoomService._parse_mod_token(token)
        try:
            return Room.objects.get(id=room_id, code=code)
        except Room.DoesNotExist:
            raise RoomNotFound("Room not found or expired.")

    @staticmethod
    @database_sync_to_async
    def verify_mod_token_for_room(room_id, token):
        try:
            token_room_id, code = RoomService._parse_mod_token(token)
            if int(room_id) != token_room_id:
                return False

            updated = Room.objects.filter(id=token_room_id, code=code).update(empty_since=None)
            return updated > 0
        except (RoomValidationError, ValueError):
            return False

    @staticmethod
    def create_room(owner, game_version, code):
        if game_version not in RoomService.ALLOWED_VERSIONS:
            raise RoomValidationError("Invalid version.")

        normalized_code = str(code or "").strip().upper()

        if not RoomService.CODE_REGEX.fullmatch(normalized_code):
            raise RoomValidationError("Code must be 1-10 characters long and contain only uppercase letters or numbers.")

        try:
            room = Room.objects.create(
                owner=owner,
                game_version=game_version,
                code=normalized_code,
            )
            return room
        except IntegrityError:
            raise RoomConflictError(f"Code {normalized_code} is already active.")

    @staticmethod
    def get_room_by_code(code):
        normalized_code = str(code or "").strip().upper()

        if not RoomService.CODE_REGEX.fullmatch(normalized_code):
            raise RoomValidationError("Code must be 1-10 characters long and contain only uppercase letters or numbers.")

        try:
            return Room.objects.get(code=normalized_code)
        except Room.DoesNotExist:
            raise RoomNotFound(f"Room {normalized_code} not found.")

    @staticmethod
    def get_room_by_id(room_id):
        try:
            return Room.objects.get(id=room_id)
        except Room.DoesNotExist:
            raise RoomNotFound("Room signal lost: not found.")

    @staticmethod
    @database_sync_to_async
    def get_room_state(room_id):
        try:
            room = Room.objects.get(id=room_id)
            return {"quotas": room.quota_data, "museum": room.museum_data}
        except Room.DoesNotExist:
            return {"quotas": None, "museum": None}

    @staticmethod
    @database_sync_to_async
    def save_room_data(room_id, quotas=None, museum=None):
        update_fields = {}
        if quotas is not None:
            update_fields["quota_data"] = quotas
        if museum is not None:
            update_fields["museum_data"] = museum

        if update_fields:
            updated = Room.objects.filter(id=room_id).update(**update_fields)
            return updated > 0
        return False

    @staticmethod
    @database_sync_to_async
    def apply_mod_day_completed(room_id, data):
        quota_number = max(1, min(MAX_QUOTA_ROWS, _to_non_negative_int(data.get("quotaNumber"), 1)))
        day_in_quota = max(1, min(3, _to_non_negative_int(data.get("dayInQuota"), 1)))
        moon = _normalize_moon(data.get("moon"))
        condition = _normalize_weather(data.get("condition"))
        collected_value = _to_non_negative_int(data.get("collectedValue"), 0)

        quota_target = data.get("quotaTarget")
        quota_fulfilled = data.get("quotaFulfilled")

        with transaction.atomic():
            try:
                room = Room.objects.select_for_update().get(id=room_id)
            except Room.DoesNotExist:
                return None

            quotas = _ensure_quota_rows(room.quota_data, quota_number)
            row = quotas[quota_number - 1]

            if quota_target is not None:
                row["quota"] = _to_non_negative_int(quota_target, 130 if quota_number == 1 else 0)

            if quota_fulfilled is not None and _to_non_negative_int(quota_fulfilled, 0) > 0:
                row["sold"] = _to_non_negative_int(quota_fulfilled, 0)

            day_key = f"day{day_in_quota}"
            row[day_key] = {
                "moon": moon,
                "weather": condition,
                "collected": collected_value,
            }

            room.quota_data = quotas
            room.empty_since = None
            room.save(update_fields=["quota_data", "empty_since"])
            return quotas

    @staticmethod
    @database_sync_to_async
    def apply_mod_quota_updated(room_id, data):
        reason = str(data.get("reason") or "")
        quota_number = max(1, min(MAX_QUOTA_ROWS, _to_non_negative_int(data.get("quotaNumber"), 1)))
        quota_target = data.get("quotaTarget")
        quota_fulfilled = data.get("quotaFulfilled")

        with transaction.atomic():
            try:
                room = Room.objects.select_for_update().get(id=room_id)
            except Room.DoesNotExist:
                return None

            quotas = _ensure_quota_rows(room.quota_data, quota_number)
            row = quotas[quota_number - 1]

            if quota_target is not None:
                row["quota"] = _to_non_negative_int(quota_target, 130 if quota_number == 1 else 0)

            if quota_fulfilled is not None:
                fulfilled_val = _to_non_negative_int(quota_fulfilled, 0)
                if reason in {"SellItems", "TestSellItems", "RoomLinked", "StartGame", "SetNewProfitQuota", "TestNextQuota"} or fulfilled_val > 0:
                    row["sold"] = fulfilled_val

            room.quota_data = quotas
            room.empty_since = None
            room.save(update_fields=["quota_data", "empty_since"])
            return quotas

    @staticmethod
    @database_sync_to_async
    def reset_room_quotas(room_id):
        fresh_quotas = [create_empty_quota(1, 130)]
        with transaction.atomic():
            try:
                room = Room.objects.select_for_update().get(id=room_id)
            except Room.DoesNotExist:
                return None

            room.quota_data = fresh_quotas
            room.empty_since = None
            room.save(update_fields=["quota_data", "empty_since"])
            return fresh_quotas

    @staticmethod
    @database_sync_to_async
    def is_user_in_room(room_id, user_id):
        return Room.objects.filter(id=room_id, participants__id=user_id).exists()

    @staticmethod
    @database_sync_to_async
    def add_user_to_room(room_id, user_id):
        try:
            with transaction.atomic():
                room = Room.objects.select_for_update().get(id=room_id)
                from django.contrib.auth.models import User
                user = User.objects.get(id=user_id)
                room.empty_since = None
                room.save(update_fields=["empty_since"])
                room.participants.add(user)
                return True
        except Exception as e:
            logger.error(f"Join error: {e}")
            return False

    @staticmethod
    @database_sync_to_async
    def remove_user_from_room(room_id, user_id):
        try:
            room = Room.objects.get(id=room_id)
            from django.contrib.auth.models import User
            user = User.objects.get(id=user_id)
            room.participants.remove(user)

            if room.participants.count() == 0:
                room.empty_since = timezone.now()
                room.save(update_fields=["empty_since"])
            return True
        except Exception:
            return False

    @staticmethod
    @database_sync_to_async
    def get_players_list(room_id, current_user_id, is_authenticated):
        try:
            room = Room.objects.get(id=room_id)
            players = []
            for p in room.participants.all():
                emoji = "👤"
                if hasattr(p, "profile"):
                    emoji = p.profile.emoji

                players.append({
                    "username": p.username,
                    "emoji": emoji,
                    "is_me": is_authenticated and p.id == current_user_id,
                })
            return players
        except Room.DoesNotExist:
            return []

    @staticmethod
    @database_sync_to_async
    def update_user_emoji(user_id, emoji):
        from users.models import UserProfile
        profile, _ = UserProfile.objects.get_or_create(user_id=user_id)
        profile.emoji = emoji
        profile.save(update_fields=["emoji"])