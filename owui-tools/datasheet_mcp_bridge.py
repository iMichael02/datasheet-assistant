"""
title: Datasheets through MCP
author: datasheet-assistant project (EPF), adapted from the Lab 4 openwebui_tool.py
version: 1.1.0
description: Read-only bridge (MCP client) to the project's datasheet-mcp server.
"""
# Same structure and security checks as the Lab 4 bridge (notebook step 7); only the four
# tool methods at the bottom differ, and it works with both MCP SDK v1 (lab: 1.27.2) and v2
# (Open WebUI ships 2.x): streamable_http_client yields 3 values in v1 and 2 in v2, and result
# fields are camelCase in v1 and snake_case in v2. The host supplies mcp and
# httpx; there is deliberately no "requirements:" line, so saving the tool doesn't pip-install
# anything into Open WebUI.
import json
import sys
import traceback
import httpx
from pydantic import BaseModel, Field
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


class Tools:
    class Valves(BaseModel):
        MCP_URL: str = Field(default='http://datasheet-mcp:8000/mcp')
        OWNER_ID: str = Field(default='', description='Exact Open WebUI user ID allowed to run this bridge')

    class UserValves(BaseModel):
        MCP_API_KEY: str = Field(default='', description='Personal MCP key; never the Open WebUI API key')

    def __init__(self):
        self.valves = self.Valves()

    async def _call(self, name, arguments, user):
        if not user or not self.valves.OWNER_ID or user.get('id') != self.valves.OWNER_ID:
            return json.dumps({'error': 'This tool is restricted to its configured owner.'})
        user_valves = user.get('valves') or self.UserValves()
        token = (user_valves.get('MCP_API_KEY', '') if isinstance(user_valves, dict)
                 else user_valves.MCP_API_KEY)
        if not token:
            return json.dumps({'error': 'Set your MCP_API_KEY in this tool\'s user valves.'})
        try:
            async with httpx.AsyncClient(
                headers={'Authorization': 'Bearer ' + token}, timeout=60,
                follow_redirects=False,
            ) as http:
                # SDK 1.27.2 yields (read, write, get_session_id); newer releases yield (read, write).
                async with streamable_http_client(self.valves.MCP_URL, http_client=http) as streams:
                    read, write = streams[0], streams[1]
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(name, arguments)
            # SDK v1 uses camelCase fields (isError, structuredContent); v2 (Open WebUI ships
            # mcp 2.x) uses snake_case (is_error, structured_content).
            is_error = getattr(result, 'is_error', None)
            if is_error is None:
                is_error = getattr(result, 'isError', False)
            structured = getattr(result, 'structured_content', None)
            if structured is None:
                structured = getattr(result, 'structuredContent', None)
            if is_error:
                return json.dumps({'error': 'The MCP tool failed. Check server configuration and logs.'})
            if structured is not None:
                return json.dumps(structured, ensure_ascii=False)
            return '\n'.join(item.text for item in (result.content or []) if getattr(item, 'type', '') == 'text')
        except Exception:
            # Do not forward raw HTTP exceptions, tokens or chat payloads to the LLM. The full
            # traceback goes to the Open WebUI container log only (docker logs open-webui); it
            # never contains the key, which is only in the request headers.
            print(f'[datasheet_mcp_bridge] {name}({arguments}) failed:\n{traceback.format_exc()}',
                  file=sys.stderr, flush=True)
            return json.dumps({'error': 'MCP connection failed. Check URL, network, key and server logs.'})

    async def list_components(self, __user__: dict = None) -> str:
        """List every datasheet available on the MCP server (file name, page count)."""
        return await self._call('list_components', {}, __user__)

    async def search_datasheet(self, component: str, query: str, max_hits: int = 5,
                               __user__: dict = None) -> str:
        """Search one component's datasheet for a keyword; returns page numbers and snippets.
        :param component: Part number as in the file name, e.g. 'BMP280', 'MAX31855', 'DS1000E'.
        :param query: Keyword or phrase, e.g. 'supply voltage', 'conversion time'.
        :param max_hits: Maximum number of hits, 1 to 20.
        """
        return await self._call('search_datasheet',
                                {'component': component, 'query': query, 'max_hits': max_hits}, __user__)

    async def get_spec(self, component: str, parameter: str, __user__: dict = None) -> str:
        """Get a verified specification of one component, with datasheet file and page.
        Report every entry with its conditions; if source is 'search', say the value is unverified.
        :param component: Part number or alias, e.g. 'BMP280', 'DHT22', 'DS1052E'.
        :param parameter: e.g. 'supply_voltage', 'temperature_accuracy', 'i2c_address', 'conversion_time'.
        """
        return await self._call('get_spec', {'component': component, 'parameter': parameter}, __user__)

    async def compare_sensors(self, parameter: str, components: list[str] = None,
                              __user__: dict = None) -> str:
        """Compare one parameter across several components, e.g. 'pressure_accuracy' for
        ['BMP180', 'BMP280', 'MPL3115A2']. Leave components empty to compare every part that has it.
        :param parameter: e.g. 'supply_voltage', 'humidity_accuracy', 'pressure_range'.
        :param components: Part numbers to compare, or empty for all.
        """
        return await self._call('compare_sensors', {'parameter': parameter, 'components': components},
                                __user__)
