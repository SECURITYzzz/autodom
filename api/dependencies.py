from arq.connections import ArqRedis
from fastapi import Request

from core.database.session import get_session

get_db = get_session


def get_arq(request: Request) -> ArqRedis:
    return request.app.state.arq
