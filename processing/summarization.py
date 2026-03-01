from services.llm import summarize_cluster


def summarize(texts: list[str]) -> str:
    return summarize_cluster(texts)
