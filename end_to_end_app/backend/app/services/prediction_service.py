from typing import NoReturn

from app.core.exceptions import ModelUnavailableError


def get_approved_model() -> NoReturn:
    raise ModelUnavailableError(
        "Approved model integration is not authorized."
    )
