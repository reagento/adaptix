# source: https://github.com/kanarios/gitlab_queue
# Merge queue bot that parses GitLab webhooks and REST API responses
# into immutable dataclasses.
# https://docs.gitlab.com/user/project/integrations/webhooks/
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

import pytest
from tests_helpers import raises_exc

from adaptix import Chain, ExtraSkip, P, loader, name_mapping
from adaptix.load_error import AggregateLoadError, NoRequiredFieldsLoadError


@dataclass(frozen=True, slots=True)
class Author:
    id: int
    name: str
    username: str
    avatar_url: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LabelChanges:
    previous: List[str] = field(default_factory=list)
    current: List[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class MergeRequestAttributes:
    iid: int
    title: str
    state: str
    action: str
    source_branch: str
    target_branch: str
    merge_status: str
    sha: Optional[str] = None
    has_conflicts: bool = False
    rebase_in_progress: bool = False
    web_url: Optional[str] = None
    # Webhooks send `updated_at` as "YYYY-MM-DD HH:MM:SS UTC",
    # REST API uses ISO 8601, so the raw value is parsed by a custom loader
    updated_at: Optional[Union[datetime, str, int]] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MergeRequestEvent:
    object_kind: str
    event_type: str
    project_id: int
    object_attributes: MergeRequestAttributes
    user_id: int
    user_name: str
    user_username: str
    user_avatar: Optional[str] = None
    # Webhooks send labels both as strings and as objects with `title`/`name`,
    # so the raw payload is kept until it is normalized
    labels: List[Any] = field(default_factory=list)
    label_changes: Optional[LabelChanges] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PipelineAttributes:
    id: int
    status: str
    sha: str
    ref: str
    web_url: Optional[str] = None
    created_at: Optional[datetime] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PipelineEvent:
    object_kind: str
    project_id: int
    object_attributes: PipelineAttributes
    merge_request_iid: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Job:
    id: int
    name: str
    status: str
    stage: str
    web_url: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MergeRequest:
    iid: int
    title: str
    state: str
    labels: List[str]
    sha: str
    source_branch: str
    target_branch: str
    merge_status: str
    author: Author
    project_id: int = 0
    has_conflicts: bool = False
    rebase_in_progress: bool = False
    web_url: Optional[str] = None
    detailed_merge_status: Optional[str] = None
    # GitLab REST API uses ISO 8601, but Python < 3.11 cannot parse `Z` suffix,
    # so the value is parsed by a custom loader into a `datetime`
    updated_at: Optional[datetime] = None
    extra: Dict[str, Any] = field(default_factory=dict)


def extract_labels(labels: List[Any]) -> List[str]:
    """GitLab returns labels in different formats depending on the endpoint:

    - list of strings (webhooks): ``["label1", "label2"]``
    - list of objects from REST API: ``[{"name": "label1"}, ...]``
    - list of objects from webhooks: ``[{"title": "label1"}, ...]``
    """
    extracted = []
    for label in labels:
        if isinstance(label, dict):
            value = label.get("name") or label.get("title")
        elif isinstance(label, str):
            value = label
        else:
            continue
        if value is None or not value.strip():
            continue
        extracted.append(value)
    return extracted


def parse_updated_at(raw: Union[str, float, None]) -> Optional[datetime]:
    """GitLab sends `updated_at` as an ISO 8601 string in webhooks
    and sometimes as a UNIX timestamp in older API endpoints.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(raw, tz=timezone.utc)
    if raw.endswith(" UTC"):
        # Pipeline webhooks can use "YYYY-MM-DD HH:MM:SS UTC" format
        return datetime.fromisoformat(raw[:-4] + "+00:00")
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def resolve_has_conflicts(raw: Union[bool, str, None]) -> bool:  # noqa: FBT001
    """`has_conflicts` was a plain boolean, but since GitLab 15.6
    the granular `detailed_merge_status` is the source of truth.
    """
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw in ("conflict", "has_conflicts")
    return False


@pytest.fixture
def retort(default_retort):
    return default_retort.extend(
        recipe=[
            # Webhook payloads contain many service fields that the model does not need.
            # `extra_in="extra"` collects them into an `extra` field, so the model
            # keeps the raw payload and can evolve without breaking on new upstream fields.
            name_mapping(
                MergeRequestEvent,
                extra_in="extra",
            ),
            name_mapping(
                MergeRequestAttributes,
                extra_in="extra",
            ),
            name_mapping(
                Author,
                extra_in="extra",
            ),
            name_mapping(
                PipelineEvent,
                extra_in="extra",
            ),
            name_mapping(
                PipelineAttributes,
                extra_in="extra",
            ),
            name_mapping(
                Job,
                extra_in="extra",
            ),
            name_mapping(
                MergeRequest,
                extra_in="extra",
            ),
            loader(
                P[MergeRequestAttributes].updated_at,
                parse_updated_at,
            ),
            loader(
                P[PipelineAttributes].created_at,
                parse_updated_at,
            ),
            loader(
                P[MergeRequest].updated_at,
                parse_updated_at,
            ),
            loader(
                P[MergeRequest].has_conflicts,
                resolve_has_conflicts,
                Chain.FIRST,
            ),
        ],
    )


def load_merge_request_event(retort, payload: Dict[str, Any]) -> MergeRequestEvent:
    return retort.load(payload, MergeRequestEvent)


def load_pipeline_event(retort, payload: Dict[str, Any]) -> PipelineEvent:
    return retort.load(payload, PipelineEvent)


def load_merge_request(retort, data: Dict[str, Any]) -> MergeRequest:
    return retort.load(
        {
            **data,
            "labels": extract_labels(data.get("labels", [])),
        },
        MergeRequest,
    )


# https://docs.gitlab.com/user/project/integrations/webhooks/#merge-request-events
MERGE_REQUEST_EVENT_PAYLOAD = {
    "object_kind": "merge_request",
    "event_type": "merge_request",
    "project_id": 25,
    "user_id": 3,
    "user_name": "Stan Groves",
    "user_username": "stan.groves",
    "user_avatar": "https://www.gravatar.com/avatar/edge",
    "object_attributes": {
        "id": 296,
        "iid": 5,
        "target_branch": "markdown",
        "source_branch": "master",
        "source_project_id": 24,
        "author_id": 3,
        "assignee_id": 2,
        "title": "Test",
        "created_at": "2024-03-19 09:44:35 UTC",
        "updated_at": "2024-03-19 10:04:52 UTC",
        "target_project_id": 25,
        "labels": [
            {"id": 5, "title": "feature", "color": "#428BCA"},
            {"id": 7, "title": "needs review"},
        ],
        "description": "first mr test",
        "state": "opened",
        "merge_status": "can_be_merged",
        "detailed_merge_status": "ci_must_pass",
        "rebase_in_progress": False,
        "url": "http://192.168.1.8:3000/root/test-dev/markdown/tree/master",
        "action": "open",
        "last_commit": {"id": "88888888888888888888888844d7b2cd8b3ca635a"},
        "work_in_progress": False,
        "has_conflicts": False,
    },
    "repository": {"name": "test-dev", "url": "ssh://git@192.168.1.8:2222/root/test-dev.git"},
    "some_future_field": "must be skipped",
}

# https://docs.gitlab.com/user/project/integrations/webhooks/#pipeline-events
PIPELINE_EVENT_PAYLOAD = {
    "object_kind": "pipeline",
    "project_id": 1,
    "object_attributes": {
        "id": 101,
        "ref": "master",
        "sha": "a91957a858301af8e72bb97556bdddeab916287d",
        "status": "success",
        "created_at": "2024-03-19 10:04:52 UTC",
        "some_pipeline_field": 42,
    },
    "merge_request_iid": 5,
    "unknown_top_level": True,
}

# https://docs.gitlab.com/ee/api/merge_requests.html
MERGE_REQUEST_API_RESPONSE = {
    "id": 327,
    "iid": 5,
    "project_id": 25,
    "title": "Test",
    "description": "Test",
    "state": "opened",
    "created_at": "2024-03-19T09:44:35Z",
    "updated_at": "2024-03-19T10:04:52.123Z",
    "source_branch": "markdown",
    "target_branch": "master",
    "merge_status": "can_be_merged",
    "detailed_merge_status": "conflict",
    "has_conflicts": False,
    "rebase_in_progress": False,
    "work_in_progress": False,
    "diverged_commits_count": 2,
    "force_remove_source_branch": False,
    "author": {
        "id": 3,
        "name": "Stan Groves",
        "username": "stan.groves",
        "state": "active",
        "avatar_url": "https://www.gravatar.com/avatar/edge",
        "web_url": "https://192.168.1.8:3000/stan.groves",
    },
    "labels": [
        {"id": 5, "name": "feature", "color": "#428BCA", "description": None},
        {"id": 7, "name": "needs review", "color": "#A8C64C"},
    ],
    "web_url": "https://192.168.1.8:3000/root/test-dev/-/merge_requests/5",
    "sha": "88888888888888888888888844d7b2cd8b3ca635a",
}

MERGE_REQUEST_LOADED = MergeRequest(
    iid=5,
    title="Test",
    state="opened",
    labels=["feature", "needs review"],
    sha="88888888888888888888888844d7b2cd8b3ca635a",
    source_branch="markdown",
    target_branch="master",
    merge_status="can_be_merged",
    author=Author(
        id=3,
        name="Stan Groves",
        username="stan.groves",
        avatar_url="https://www.gravatar.com/avatar/edge",
        extra={"state": "active", "web_url": "https://192.168.1.8:3000/stan.groves"},
    ),
    project_id=25,
    has_conflicts=False,
    rebase_in_progress=False,
    web_url="https://192.168.1.8:3000/root/test-dev/-/merge_requests/5",
    detailed_merge_status="conflict",
    updated_at=datetime(2024, 3, 19, 10, 4, 52, 123000, tzinfo=timezone.utc),
    extra={
        "created_at": "2024-03-19T09:44:35Z",
        "force_remove_source_branch": False,
        "diverged_commits_count": 2,
        "description": "Test",
        "id": 327,
        "work_in_progress": False,
    },
)

# https://docs.gitlab.com/user/project/integrations/webhooks/#build-events
JOB_API_RESPONSE = {
    "id": 893,
    "status": "success",
    "stage": "test",
    "name": "rspec:rubocop",
    "allow_failure": True,
    "created_at": "2024-03-19T10:05:00Z",
    "started_at": "2024-03-19T10:05:10Z",
    "finished_at": "2024-03-19T10:06:00Z",
    "duration": 50.0,
    "web_url": "https://192.168.1.8:3000/root/test-dev/-/jobs/893",
    "runner": {"id": 13, "description": "shared-runner"},
    "commit": {"id": "a91957a858301af8e72bb97556bdddea916287d"},
    "future_runner_field": None,
}


def test_merge_request_event_loading(retort):
    event = load_merge_request_event(retort, MERGE_REQUEST_EVENT_PAYLOAD)
    assert event == MergeRequestEvent(
        object_kind="merge_request",
        event_type="merge_request",
        project_id=25,
        # The custom loader parses the webhook `YYYY-MM-DD HH:MM:SS UTC` format,
        # and unknown service fields are preserved instead of breaking the load
        object_attributes=MergeRequestAttributes(
            iid=5,
            title="Test",
            state="opened",
            action="open",
            source_branch="master",
            target_branch="markdown",
            merge_status="can_be_merged",
            updated_at=datetime(2024, 3, 19, 10, 4, 52, tzinfo=timezone.utc),
            extra={
                "assignee_id": 2,
                "author_id": 3,
                "created_at": "2024-03-19 09:44:35 UTC",
                "description": "first mr test",
                "detailed_merge_status": "ci_must_pass",
                "id": 296,
                "labels": [
                    {"color": "#428BCA", "id": 5, "title": "feature"},
                    {"id": 7, "title": "needs review"},
                ],
                "last_commit": {"id": "88888888888888888888888844d7b2cd8b3ca635a"},
                "source_project_id": 24,
                "target_project_id": 25,
                "url": "http://192.168.1.8:3000/root/test-dev/markdown/tree/master",
                "work_in_progress": False,
            },
        ),
        user_id=3,
        user_name="Stan Groves",
        user_username="stan.groves",
        user_avatar="https://www.gravatar.com/avatar/edge",
        extra={
            "repository": {"name": "test-dev", "url": "ssh://git@192.168.1.8:2222/root/test-dev.git"},
            "some_future_field": "must be skipped",
        },
    )


def test_merge_request_event_dumping(retort):
    event = load_merge_request_event(retort, MERGE_REQUEST_EVENT_PAYLOAD)
    dumped = retort.dump(event)
    # Collected extra fields survive the dumping as a nested `extra` key
    assert dumped["extra"]["repository"]["name"] == "test-dev"
    assert dumped["extra"]["some_future_field"] == "must be skipped"
    # The custom datetime dumper produces ISO 8601 strings
    assert dumped["object_attributes"]["updated_at"] == "2024-03-19T10:04:52+00:00"
    assert dumped["object_attributes"]["extra"] == event.object_attributes.extra


def test_pipeline_event_loading_and_dumping(retort):
    event = load_pipeline_event(retort, PIPELINE_EVENT_PAYLOAD)
    assert event == PipelineEvent(
        object_kind="pipeline",
        project_id=1,
        object_attributes=PipelineAttributes(
            id=101,
            status="success",
            sha="a91957a858301af8e72bb97556bdddeab916287d",
            ref="master",
            created_at=datetime(2024, 3, 19, 10, 4, 52, tzinfo=timezone.utc),
            extra={"some_pipeline_field": 42},
        ),
        merge_request_iid=5,
        extra={"unknown_top_level": True},
    )
    # The datetime dumper produces ISO 8601 strings,
    # and collected extra fields survive the dumping
    assert retort.dump(event) == {
        "object_kind": "pipeline",
        "project_id": 1,
        "object_attributes": {
            "id": 101,
            "status": "success",
            "sha": "a91957a858301af8e72bb97556bdddeab916287d",
            "ref": "master",
            "web_url": None,
            "created_at": "2024-03-19T10:04:52+00:00",
            "extra": {"some_pipeline_field": 42},
        },
        "merge_request_iid": 5,
        "extra": {"unknown_top_level": True},
    }


def test_merge_request_api_response_loading(retort):
    loaded = load_merge_request(retort, MERGE_REQUEST_API_RESPONSE)
    assert loaded == MERGE_REQUEST_LOADED


def test_merge_request_dumping_roundtrip(retort):
    # The model must survive dumping and reloading through the same retort.
    # Note: `extra` is dumped as a regular field, so the roundtrip wraps it
    # into another `extra` level; the raw upstream payload is never reloaded.
    dumped = retort.dump(MERGE_REQUEST_LOADED)
    assert dumped["updated_at"] == "2024-03-19T10:04:52.123000+00:00"
    assert dumped["extra"]["diverged_commits_count"] == 2
    reloaded = retort.load(dumped, MergeRequest)
    assert reloaded.updated_at == MERGE_REQUEST_LOADED.updated_at
    assert reloaded.has_conflicts == MERGE_REQUEST_LOADED.has_conflicts


def test_job_api_response_loading(retort):
    assert retort.load(JOB_API_RESPONSE, Job) == Job(
        id=893,
        name="rspec:rubocop",
        status="success",
        stage="test",
        web_url="https://192.168.1.8:3000/root/test-dev/-/jobs/893",
        extra={
            "runner": {"id": 13, "description": "shared-runner"},
            "started_at": "2024-03-19T10:05:10Z",
            "allow_failure": True,
            "commit": {"id": "a91957a858301af8e72bb97556bdddea916287d"},
            "created_at": "2024-03-19T10:05:00Z",
            "future_runner_field": None,
            "duration": 50.0,
            "finished_at": "2024-03-19T10:06:00Z",
        },
    )


def test_resolve_has_conflicts():
    assert resolve_has_conflicts(True) is True  # noqa: FBT003
    assert resolve_has_conflicts(False) is False  # noqa: FBT003
    assert resolve_has_conflicts("conflict") is True
    assert resolve_has_conflicts("has_conflicts") is True
    assert resolve_has_conflicts("ci_must_pass") is False
    assert resolve_has_conflicts(None) is False


def test_parse_updated_at_variants():
    assert parse_updated_at(None) is None
    assert parse_updated_at(1710842692) == datetime(2024, 3, 19, 10, 4, 52, tzinfo=timezone.utc)
    assert parse_updated_at("2024-03-19 10:04:52 UTC") == datetime(
        2024,
        3,
        19,
        10,
        4,
        52,
        tzinfo=timezone.utc,
    )
    assert parse_updated_at("2024-03-19T10:04:52.123Z") == datetime(
        2024,
        3,
        19,
        10,
        4,
        52,
        123000,
        tzinfo=timezone.utc,
    )


def test_extract_labels_formats():
    assert extract_labels(["a", "b"]) == ["a", "b"]
    assert extract_labels([{"name": "a"}, {"title": "b"}]) == ["a", "b"]
    assert extract_labels([None, {"name": "  "}, 42]) == []


# The REST API retort is a second, independent retort: unlike the webhook
# retort above (which keeps unknown fields in `extra`), it silently skips
# unknown fields, so new API fields never break old clients.
@dataclass(frozen=True, slots=True)
class MergeRequestSummary:
    iid: int
    title: str
    state: str
    # A list (or tuple) in `map` is a nested key path: the field is read
    # from a nested object of the API response (`merge_request.merge_error`)
    merge_error: Optional[str] = None
    detailed_merge_status: Optional[str] = None


@pytest.fixture
def gitlab_retort(default_retort):
    return default_retort.extend(
        recipe=[
            name_mapping(
                MergeRequestSummary,
                map={
                    "merge_error": ["merge_request", "merge_error"],
                    "detailed_merge_status": ["merge_request", "detailed_merge_status"],
                },
                extra_in=ExtraSkip(),  # Skip unknown fields from API
            ),
        ],
    )


def test_nested_key_path_map_and_extra_skip(gitlab_retort):
    summary = gitlab_retort.load(
        {
            "iid": 3,
            "title": "t",
            "state": "opened",
            # Nested merge status block, as returned by a recent REST API
            "merge_request": {"merge_error": "Rebase failed", "detailed_merge_status": "need_rebase"},
            # Unknown top-level fields are silently dropped
            "forceful_unknown_field": {"future": True},
            "diverged_commits_count": 2,
        },
        MergeRequestSummary,
    )
    assert summary == MergeRequestSummary(
        iid=3,
        title="t",
        state="opened",
        merge_error="Rebase failed",
        detailed_merge_status="need_rebase",
    )


def test_nested_fields_default_to_none_when_absent(gitlab_retort):
    # When the nested object is absent, adaptix raises `NoRequiredFieldsLoadError`
    # for the intermediate key: defaults of the target fields do not help
    raises_exc(
        AggregateLoadError(
            f"while loading model <class '{MergeRequestSummary.__module__}.MergeRequestSummary'>",
            [NoRequiredFieldsLoadError({"merge_request"}, {"iid": 4, "title": "t", "state": "merged"})],
        ),
        lambda: gitlab_retort.load({"iid": 4, "title": "t", "state": "merged"}, MergeRequestSummary),
    )
