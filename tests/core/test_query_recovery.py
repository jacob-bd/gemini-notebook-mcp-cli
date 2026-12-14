"""Recovery of consumer queries after a streaming disconnect."""

import time
import unittest
from unittest.mock import Mock, patch

import httpx

from notebooklm_tools.core.conversation import ConversationMixin


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=ConversationMixin)
        self.client._extract_citation_data.return_value = {"references": ["citation"]}
        self.frame = ["answer", None, ["chat"], None, [[], None, None, [], 1]]
        self.answer = ["a", [10, 5], 2, None, [self.frame], 2]
        self.prompt = ["p", [10, 4], 1, "question", None, 2]
        self.result = [[self.answer, self.prompt]]
        self.client._call_rpc.return_value = self.result

    def recover(self, deadline=None):
        return ConversationMixin._recover_interrupted_query(
            self.client, "notebook", "chat", "question", 10_000_000_003, deadline
        )

    @patch("notebooklm_tools.core.conversation.time.sleep")
    def test_wait_for_completed_turn_and_keep_citations(self, sleep):
        pending = self.answer[:5] + [1]
        self.client._call_rpc.side_effect = [[[pending, self.prompt]], self.result]
        self.assertEqual(self.recover(), ("answer", {"references": ["citation"]}, "chat"))
        sleep.assert_called_once_with(1)
        self.assertEqual(self.client._call_rpc.call_count, 2)

    def test_no_stale_repeated_question(self):
        self.prompt[1] = [10, 2]
        self.assertIsNone(self.recover())

    def test_two_fresh_questions_already_present_on_first_poll(self):
        original = ["original", [10, 3], 1, "question"]
        self.result[0].extend([self.answer[:5] + [1], original])
        self.assertIsNone(self.recover())

    def test_previous_question_before_request_is_safe_even_with_more_pages(self):
        self.result[0].extend([self.answer, ["old", [10, 2], 1, "question"]])
        self.result.append("older-page")
        self.assertIsNotNone(self.recover())

    def test_incomplete_history_cannot_establish_unique_prompt(self):
        self.result.append("older-page")
        self.assertIsNone(self.recover())

    def test_missing_prompt_identity(self):
        self.prompt[0] = None
        self.assertIsNone(self.recover())

    @patch("notebooklm_tools.core.conversation.time.monotonic")
    def test_late_history_is_discarded(self, clock):
        for deadline, budget in [(12, 2), (None, 60)]:
            with self.subTest(deadline=deadline):
                clock.return_value = 10

                def late(*args, budget=budget, **kwargs):
                    self.assertEqual(kwargs["timeout"], budget)
                    clock.return_value += budget
                    return self.result

                self.client._call_rpc.side_effect = late
                self.assertIsNone(self.recover(deadline))

    @patch("notebooklm_tools.core.conversation.time.sleep")
    def test_recovery_does_not_retry_connection_or_refresh_auth(self, sleep):
        client = ConversationMixin(cookies={"test": "cookie"}, csrf_token="test")
        request = httpx.Request("POST", "https://example.org")
        with (
            patch.object(client, "_get_client") as http,
            patch.object(client, "_refresh_auth_tokens") as refresh,
            patch.object(client, "_try_reload_or_headless_auth", return_value=False),
        ):
            post = http.return_value.post
            post.side_effect = [httpx.ConnectError("lost"), httpx.Response(401, request=request)]
            for _ in range(2):
                assert client._recover_interrupted_query("nb", "chat", "q", 0, None) is None
            self.assertEqual(post.call_count, 2)
            refresh.assert_not_called()
            sleep.assert_not_called()

    def test_no_other_question(self):
        self.prompt[3] = "another question"
        self.assertIsNone(self.recover())

    def test_no_other_conversation(self):
        self.frame[2][0] = "another chat"
        self.assertIsNone(self.recover())

    def test_no_thinking_or_empty_reply(self):
        self.frame[4][-1] = 2
        self.assertIsNone(self.recover())
        self.frame[4][-1] = 1
        self.frame[0] = ""
        self.assertIsNone(self.recover())

    def test_deadline(self):
        self.assertIsNone(self.recover(deadline=-1))
        self.client._call_rpc.assert_not_called()

    def test_missing_or_failed_history(self):
        self.client._call_rpc.side_effect = [[], [[self.answer]], httpx.ReadError("lost")]
        for _ in range(3):
            self.assertIsNone(self.recover())

    @patch("notebooklm_tools.core.conversation.time.sleep")
    def test_abort_if_new_turn_replaces_pending_turn(self, sleep):
        pending = self.answer[:5] + [1]
        other = ["other", *self.prompt[1:]]
        self.client._call_rpc.side_effect = [[[pending, self.prompt]], [[self.answer, other]]]
        self.assertIsNone(self.recover())

    @patch("notebooklm_tools.core.conversation._httpx.Client")
    def test_stream_disconnect_does_not_replay_post(self, http):
        client = ConversationMixin(cookies={"test": "cookie"}, csrf_token="test")
        stream = http.return_value.__enter__.return_value.stream
        response = stream.return_value.__enter__.return_value
        response.iter_text.side_effect = httpx.RemoteProtocolError("incomplete chunked read")
        self.prompt[1] = [time.time_ns() // 1_000_000_000 + 1, 0]
        with patch.object(client, "_call_rpc", return_value=self.result) as rpc:
            result = client.query(
                "notebook", "question", source_ids=["src"], conversation_id="chat"
            )
        stream.assert_called_once()
        rpc.assert_called_once()
        self.assertEqual(result["answer"], "answer")
        self.assertEqual(result["turn_number"], 1)

    @patch("notebooklm_tools.core.conversation._httpx.Client")
    def test_missing_turn_preserves_original_disconnect(self, http):
        client = ConversationMixin(cookies={"test": "cookie"}, csrf_token="test")
        stream = http.return_value.__enter__.return_value.stream
        error = httpx.RemoteProtocolError("Server disconnected without sending a response")
        stream.return_value.__enter__.side_effect = error
        with (
            patch.object(client, "_call_rpc", return_value=[]),
            self.assertRaises(httpx.RemoteProtocolError) as exc,
        ):
            client.query("notebook", "question", source_ids=["src"], conversation_id="chat")
        self.assertIs(exc.exception, error)
        stream.assert_called_once()
