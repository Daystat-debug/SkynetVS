import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from modules.diagnostic_sync import client, schema
from modules.runtime_observation_trace import RuntimeObservationTrace, EVENT_KIND


class DiagnosticSyncTests(unittest.TestCase):
    def trace(self, logger, sink):
        return RuntimeObservationTrace(logger,project_root=Path.cwd(),history_base="data/learning",sync_sink=sink)

    def test_sink_error_preserves_command_return_and_primary_exception(self):
        logger=Mock()
        trace=self.trace(logger,Mock(side_effect=OSError()))
        with trace.command():
            result=42
        self.assertEqual(result,42)
        err=ValueError("private fixture")
        with self.assertRaises(ValueError) as raised, trace.command():
            raise err
        self.assertIs(raised.exception,err)
        rows=[call.args[1] for call in logger.event.call_args_list]
        self.assertEqual([r["event"] for r in rows],
                         ["COMMAND_ENTERED","COMMAND_RETURNED","COMMAND_ENTERED","COMMAND_RAISED"])
        self.assertNotIn("private fixture",json.dumps(rows))

    def test_local_log_failure_does_not_skip_sync(self):
        logger,sink=Mock(),Mock()
        logger.event.side_effect=OSError()
        self.trace(logger,sink).session_started()
        sink.assert_called_once_with(*logger.event.call_args.args)
        self.assertEqual(sink.call_args.args[0],EVENT_KIND)

    def test_wrong_ack_is_never_confirmation(self):
        keys=[uuid4().hex for _ in range(2)]
        for reply in ({"confirmed":[]},{"confirmed":keys[::-1]},{"confirmed":keys,"extra":True}):
            with self.subTest(reply=reply), patch.object(client.http.client,"HTTPConnection") as conn:
                response=conn.return_value.getresponse.return_value
                response.status=200
                response.read.return_value=schema.encode(reply)
                with self.assertRaisesRegex(client.DeliveryError,"invalid_ack"):
                    client.post([(k,b"{}") for k in keys],schema.PORT)

    def test_duplicate_keys_and_invalid_values(self):
        with self.assertRaises(ValueError):
            schema.decode(b'{"events":[],"events":[]}')
        sink=Mock()
        probe=self.trace(Mock(),sink)
        probe.session_started()
        row=dict(sink.call_args.args[1],kind=EVENT_KIND,event_id=uuid4().hex)
        self.assertTrue(schema.canonical(row))
        for fields in ({"schema":True},{"phrase_sequence":True},{"reason":"free text"},
                       {"control_state":"ACTIVE"},{"session_id":"x"*32},{"audio":""}):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                schema.canonical(dict(row,**fields))


if __name__=="__main__":
    unittest.main()
