"""Exercise the shipped MCP protocol and result shape without Graph requests."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import anyio

from backend.integrations.facebook.mcp_client import FacebookMCPClient, FacebookMCPConfig


class MCPTransportTests(unittest.TestCase):
    def test_shipped_server_can_return_a_tool_result(self):
        source = Path(__file__).resolve().parents[2] / 'facebook-mcp-server'
        with tempfile.TemporaryDirectory(prefix='mar-mcp-fixture-') as directory:
            fixture = Path(directory)
            for file in source.glob('*.py'):
                shutil.copyfile(file, fixture / file.name)
            client = FacebookMCPClient(FacebookMCPConfig(
                python=sys.executable, server_path=str(fixture / 'server.py'),
                access_token='fixture-never-sent', page_id='1', cwd=directory,
            ))
            local_comment = {'message': 'This is awful'}
            async def invoke_local_tool():
                return await client._call_tool('filter_negative_comments', {'comments': {'data': [local_comment]}})
            result = anyio.run(invoke_local_tool)
            self.assertEqual(result, [local_comment])
