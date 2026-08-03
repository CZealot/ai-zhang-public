from app.schemas import HistoryMessage


def to_history_messages(records: list[dict]) -> list[HistoryMessage]:
    return [HistoryMessage(**r) for r in records]
