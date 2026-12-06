"""`owner` in profile and transformation listings (Babel multi-user mode).

Babel's provisioning (system token) must tell the shared defaults (owner
null) from people's own transformations and podcast profiles. The list
routes fill `owner` in multi-user mode; anywhere else the field is never set
and therefore left out of the JSON, so responses stay exactly upstream's.
"""

from typing import Any, Dict, List, Optional, TypeVar

from pydantic import BaseModel, Field, model_serializer

from open_notebook.babel.config import is_multiuser_enabled


class BabelOwnerMixin(BaseModel):
    owner: Optional[str] = Field(
        None,
        description=(
            "Babel multi-user mode only (list routes): the Babel user id that "
            "owns the record, null for a shared default"
        ),
    )

    @model_serializer(mode="wrap")
    def _babel_owner_only_when_set(self, handler: Any) -> Any:
        data = handler(self)
        if isinstance(data, dict) and "owner" not in self.model_fields_set:
            data.pop("owner", None)
        return data


OwnedT = TypeVar("OwnedT", bound=BabelOwnerMixin)

_TABLES = {"transformation", "episode_profile", "speaker_profile"}


async def with_owners(table: str, responses: List[OwnedT]) -> List[OwnedT]:
    """Set `owner` on list responses in multi-user mode (no-op otherwise)."""
    if not is_multiuser_enabled() or not responses:
        return responses
    if table not in _TABLES:
        raise ValueError(f"Unsupported table {table}")
    from open_notebook.database.repository import repo_query

    rows = await repo_query(f"SELECT id, owner FROM {table}")
    owners: Dict[str, Optional[str]] = {str(r["id"]): r.get("owner") for r in rows}
    for response in responses:
        response.owner = owners.get(str(getattr(response, "id", "")))
    return responses
