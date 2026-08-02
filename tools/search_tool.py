from __future__ import annotations

import json
import urllib.error
import urllib.request

from pydantic import BaseModel, Field

from config.settings import settings
from tools.base import Tool, ToolResult

REQUEST_TIMEOUT_SECONDS = 20
MAX_RESULTS = 5
TAVILY_SEARCH_URL = "https://api.tavily.com/search"


class SearchToolInput(BaseModel):
    query: str = Field(description="Search query")


class SearchTool(Tool):
    name = "search"
    description = (
        "Search the web for a query and return a short answer plus source snippets/URLs. "
        "Uses the Tavily search API (needs TAVILY_API_KEY) - a real web index, not limited "
        "to encyclopedic/factual topics."
    )
    input_model = SearchToolInput
    is_write = False

    def execute(self, params: SearchToolInput) -> ToolResult:
        if not settings.tavily_api_key:
            return ToolResult(success=False, error="TAVILY_API_KEY is not set - add it to .env.")

        payload = json.dumps(
            {
                "api_key": settings.tavily_api_key,
                "query": params.query,
                "search_depth": "basic",
                "max_results": MAX_RESULTS,
                "include_answer": True,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            TAVILY_SEARCH_URL,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:  # noqa: S310
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            return ToolResult(success=False, error=str(exc))

        lines: list[str] = []
        if data.get("answer"):
            lines.append(data["answer"])
        for result in data.get("results", [])[:MAX_RESULTS]:
            title = result.get("title", "")
            url = result.get("url", "")
            content = result.get("content", "")
            lines.append(f"{title} ({url}): {content}")

        if not lines:
            return ToolResult(success=True, output=f"No results found for '{params.query}'.")
        return ToolResult(success=True, output="\n".join(lines))
