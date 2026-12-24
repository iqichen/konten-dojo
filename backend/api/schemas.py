from typing import Dict, List, Optional, Literal
from pydantic import AliasChoices, BaseModel, Field
from backend.ai.satori_identity import MODEL_TAG


class NewGameReq(BaseModel):
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["saint", "saint", "saint"]
    auto_riichi_tsumogiri: bool = True


class SessionRevision(BaseModel):
    session_id: Optional[str] = None
    rev: Optional[int] = None


class UndoReq(SessionRevision):
    target_step: Optional[int] = Field(default=None, ge=0)


class ActionReq(SessionRevision):
    action_idx: int
    action_id: Optional[int] = Field(default=None, ge=0, le=681)


class DiffReq(SessionRevision):
    difficulties: List[str]


class PuzzleReq(BaseModel):
    stage: str = "all"
    num_choices: int = 4
    level: Literal["silver", "gold", "jade", "throne", "guided", "standard", "challenge"] = "gold"


class TeachingReq(BaseModel):
    model_tag: Optional[str] = None
    # Keep the full native attack distributions and action-local rule metrics.
    evidence: Optional[List[dict]] = Field(
        default=None, validation_alias=AliasChoices("evidence", "teachingEvidence"))
    board: dict


class ExplainDiffReq(TeachingReq):
    ai_pai: str
    user_pai: str
    ai_reach: bool = False
    user_reach: bool = False
    draws: Optional[List[str]] = None


class ExplainCallReq(TeachingReq):
    first: dict
    other: dict
    picked_action_id: Optional[int] = Field(default=None, ge=0, le=681)
    selection: Optional[Literal["first", "other", "outside"]] = None


class PublicRolloutReq(BaseModel):
    model_config = {"extra": "forbid"}
    puzzle_id: str = Field(min_length=1)
    other_idx: Optional[int] = None
    other_id: Optional[int] = Field(default=None, ge=0, le=681)
    n: Literal[500] = 500


class JobReq(BaseModel):
    model_config = {"extra": "forbid"}
    job_id: str = Field(min_length=1)


class ImportGameReq(SessionRevision):
    seed: int
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["saint", "saint", "saint"]
    auto_riichi_tsumogiri: bool = True
    pov_seat: int = 0
    init_state: Optional[dict] = None
    # Satori 2.0 omitted the empty action list at the opening.
    steps: List[Dict[str, int]] = Field(default_factory=list)
    max_choices: int = 2
    actual_idx: Optional[int] = None
    actual_id: Optional[int] = Field(default=None, ge=0, le=681)
    actual_label: Optional[str] = None


class ReviewPaipuReq(BaseModel):
    content_b64: str


class MajsoulImportJobReq(BaseModel):
    model_tag: Literal[MODEL_TAG]
    paipu_id: Optional[str] = None
    content_b64: Optional[str] = None
    mode: str = "puzzle"  # "puzzle" | "mistakes" | "play"
    pov_seat: int = 0
    player_name: str = ""
    wall_mode: str = "original"  # "original" | "random"
    items: List[dict] = []


class MajsoulLoadTurnReq(SessionRevision):
    job_id: str
    item_index: int = 0
    target_mode: str = "puzzle"  # "puzzle" | "play"
    wall_mode: Optional[str] = None  # override job wall_mode ("original" | "random")
    num_choices: int = 4
    difficulties: List[str] = ["konten", "konten", "konten"]


class PaipuTagManageRequest(BaseModel):
    old_tag: str
    new_tag: Optional[str] = None


class PaipuMetaReq(BaseModel):
    starred: Optional[bool] = None
    tags: Optional[List[str]] = None


class SavePaipuReq(PaipuMetaReq):
    category: str = "puzzle"  # "puzzle" | "play" | "majsoul" | "mistake_set"
    payload: dict
    source: Optional[str] = None
    pov_seat: Optional[int] = None


class OpenSavedMajsoulReq(BaseModel):
    entry_id: str
    mode: str = "mistakes"  # "mistakes" | "puzzle" | "play"
    pov_seat: Optional[int] = None
    item_index: Optional[int] = None  # if single turn from seat's bads list
    wall_mode: str = "original"


class ImportPaipuUrlReq(BaseModel):
    url: str
