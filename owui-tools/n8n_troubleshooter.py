"""
title: Datasheet Troubleshooter (n8n)
author: datasheet-assistant project (EPF), Lab 5 Exercise 4
version: 1.0.0
description: Sends a hardware problem to the n8n troubleshooting agent (webhook) and returns its checklist.
"""
# The n8n workflow (step 11) does the work: AI Agent + Ollama + MCP datasheet tools.
# This tool only forwards {component, question} to its webhook. httpx is supplied by Open WebUI.
import json

import httpx
from pydantic import BaseModel, Field


class Tools:
    class Valves(BaseModel):
        N8N_WEBHOOK_URL: str = Field(
            default="http://n8n:5678/webhook/datasheet-troubleshoot",
            description="Production webhook URL as seen from the open-webui container (no /n8n prefix)")
        N8N_WEBHOOK_KEY: str = Field(
            default="", description="Value of the X-Webhook-Key header (n8n Header Auth credential)")
        TIMEOUT_S: int = Field(default=300, description="The agent runs several LLM and tool calls")

    def __init__(self):
        self.valves = self.Valves()

    async def troubleshoot_hardware(self, component: str, question: str, __event_emitter__=None) -> str:
        """
        Diagnose a problem with one of the electronic parts (sensor wiring, wrong readings, no
        response, faults, power). Returns a numbered troubleshooting checklist based on the
        datasheets, with page references. Use it for "it doesn't work" questions, not for
        simple spec lookups.
        :param component: Part number, e.g. 'BMP280', 'DS18B20', 'MAX31855', 'HTU21D', 'DHT22'.
        :param question: The symptom in the user's words, e.g. 'always reads 85 °C'.
        :return: The checklist from the n8n agent.
        """
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {
                "description": f"Asking the n8n troubleshooting agent about the {component}…", "done": False}})
        try:
            async with httpx.AsyncClient(timeout=self.valves.TIMEOUT_S, follow_redirects=False) as http:
                r = await http.post(self.valves.N8N_WEBHOOK_URL,
                                    json={"component": component, "question": question},
                                    headers={"X-Webhook-Key": self.valves.N8N_WEBHOOK_KEY})
            if r.status_code in (401, 403):
                result = "Error: the n8n webhook rejected the key (check N8N_WEBHOOK_KEY)."
            elif r.status_code == 404:
                result = ("Error: webhook not found. Is the workflow published/active, and does the "
                          "URL use /webhook/ (not /webhook-test/ and without /n8n)?")
            elif r.status_code >= 400:
                result = f"Error: the n8n workflow failed (HTTP {r.status_code}). See its Executions list."
            else:
                try:
                    data = r.json()
                    result = data.get("answer") or data.get("output") or json.dumps(data, ensure_ascii=False)
                except ValueError:
                    result = r.text
        except httpx.TimeoutException:
            result = f"Error: no answer from n8n within {self.valves.TIMEOUT_S} s."
        except httpx.HTTPError:
            result = "Error: cannot reach n8n. Check N8N_WEBHOOK_URL and that the n8n container is up."
        if __event_emitter__:
            await __event_emitter__({"type": "status", "data": {"description": "n8n agent done", "done": True}})
        return result
