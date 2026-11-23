"""Web Research Agent coordinating Firecrawl and Playwright MCP tools."""
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.data.crawler import crawler
from src.telemetry.otel_audit import trace_agent_execution


class WebResearchAgent(BaseAgent):
    """Conducts online research and retrieves product page details when necessary."""

    def __init__(self):
        super().__init__(name="WebResearcher", role="Discover and scrape digital product evidence")

    @trace_agent_execution(agent_name="WebResearcher", event_type="web_research")
    async def process(self, state: AgentState) -> AgentState:
        # Check if query references an explicit URL or external resource
        query_text = state.query.raw_query
        
        if "http://" in query_text or "https://" in query_text:
            for word in query_text.split():
                if word.startswith("http://") or word.startswith("https://"):
                    scraped_info = await crawler.scrape_url(word)
                    state.crawled_evidence.append(scraped_info)
                    state.audit_notes.append(f"WebResearcher scraped live URL: {word}")
        else:
            state.audit_notes.append("WebResearcher: Seed repository evidence is sufficient, skipping live crawl.")

        return state
