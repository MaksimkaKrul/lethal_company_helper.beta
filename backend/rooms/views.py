from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from .services import RoomService
from .exceptions import RoomError, RoomNotFound, RoomConflictError, RoomValidationError, RoomInternalError
from core.auth import CsrfExemptSessionAuthentication


def _serialize_room(room, include_mod_token=False):
    payload = {
        "id": room.id,
        "code": room.code,
        "gameVersion": room.game_version,
    }
    if include_mod_token:
        payload["modToken"] = RoomService.generate_mod_token(room)
    return payload


class RoomCreateView(APIView):
    authentication_classes = [CsrfExemptSessionAuthentication]

    def post(self, request):
        try:
            room = RoomService.create_room(
                owner=request.user,
                game_version=request.data.get("gameVersion"),
                code=request.data.get("code"),
            )
            include_token = bool(request.user and request.user.is_authenticated)
            return Response(
                _serialize_room(room, include_mod_token=include_token),
                status=status.HTTP_201_CREATED,
            )
        except RoomValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except RoomConflictError as e:
            return Response({"error": str(e)}, status=status.HTTP_409_CONFLICT)
        except RoomInternalError as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except RoomError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class RoomDetailByCodeView(APIView):
    authentication_classes = [CsrfExemptSessionAuthentication]

    def get(self, request, code):
        try:
            room = RoomService.get_room_by_code(code)
            include_token = bool(request.user and request.user.is_authenticated)
            return Response(
                _serialize_room(room, include_mod_token=include_token),
                status=status.HTTP_200_OK,
            )
        except RoomValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except RoomNotFound as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)


class RoomDetailView(APIView):
    authentication_classes = [CsrfExemptSessionAuthentication]

    def get(self, request, pk):
        try:
            room = RoomService.get_room_by_id(pk)
            include_token = bool(request.user and request.user.is_authenticated)
            return Response(
                _serialize_room(room, include_mod_token=include_token),
                status=status.HTTP_200_OK,
            )
        except RoomNotFound as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)


class RoomModResolveView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = [CsrfExemptSessionAuthentication]

    def post(self, request):
        try:
            room = RoomService.get_room_by_mod_token(request.data.get("token"))
            return Response(
                _serialize_room(room, include_mod_token=False),
                status=status.HTTP_200_OK,
            )
        except RoomValidationError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except RoomNotFound as e:
            return Response({"error": str(e)}, status=status.HTTP_404_NOT_FOUND)