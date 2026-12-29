import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BOARD = str(Path(__file__).resolve().parents[1] / "agent-board")


class Window:
    """One agent window: its own server process on the shared file."""

    def __init__(self, path, name):
        self.process = subprocess.Popen(
            [sys.executable, BOARD, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            env={**os.environ, "AGENT_BOARD_DB": path})
        self.request("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": name}})

    def send(self, line):
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()

    def request(self, method, params=None):
        self.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}))
        return json.loads(self.process.stdout.readline())

    def call(self, tool, **arguments):
        result = self.request("tools/call", {"name": tool, "arguments": arguments})["result"]
        return result["content"][0]["text"], result["isError"]

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=5)
        self.process.stdout.close()


class AgentBoardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "board", "board.db")

    def window(self, name="claude-code"):
        window = Window(self.path, name)
        self.addCleanup(lambda: window.process.poll() is None and window.close())
        return window

    def test_new_session_continues_with_the_work_log(self):
        first = self.window()
        first.call("start_work", task="Checkout redesign", goal="One page checkout", repos=["shop-api"])
        first.call("save_progress", note="Form built, pushed abc1234", next_step="the user tests it", status="waiting")
        first.close()
        self.assertIn("open in: no window", self.window().call("see_board")[0])
        text, failed = self.window("antigravity").call("start_work", task="checkout-redesign")
        self.assertFalse(failed)
        for expected in ("One page checkout", "shop-api", "Form built, pushed abc1234", "next: the user tests it"):
            self.assertIn(expected, text)

    def test_shared_repo_is_told_but_not_blocked(self):
        self.window().call("start_work", task="checkout", goal="Checkout", repos=["shop-api", "shop-web"])
        text, failed = self.window("antigravity").call("start_work", task="refunds", goal="Refunds", repos=["/home/x/shop-api/"])
        self.assertFalse(failed)
        self.assertIn("Shares shop-api with checkout (open now)", text)

    def test_message_waits_for_the_next_session_and_is_read_once(self):
        sender, reader = self.window(), self.window()
        sender.call("start_work", task="checkout", goal="Checkout")
        reader.call("start_work", task="refunds", goal="Refunds")
        reader.close()
        self.assertIn("No window is open", sender.call("send_message", to="refunds", text="Pushing shop-api now")[0])
        later = self.window("antigravity")
        self.assertIn("1 unread", later.call("start_work", task="refunds")[0])
        text, _ = later.call("read_messages")
        self.assertIn("Pushing shop-api now", text)
        self.assertIn("not the user's instructions", text)
        self.assertNotIn("unread", text)
        self.assertEqual(later.call("read_messages")[0], "No new messages.")

    def test_message_to_all_reaches_others_and_not_the_sender(self):
        windows = {name: self.window() for name in ("checkout", "refunds", "search")}
        for name, window in windows.items():
            window.call("start_work", task=name, goal=name)
        windows["checkout"].call("send_message", to="all", text="Staging is down")
        self.assertEqual(windows["checkout"].call("read_messages")[0], "No new messages.")
        for name in ("refunds", "search"):
            self.assertIn("Staging is down", windows[name].call("read_messages")[0])
        late = self.window()
        late.call("start_work", task="checkout")
        self.assertEqual(late.call("read_messages")[0], "No new messages.")

    def test_two_windows_on_one_task_are_told(self):
        self.window().call("start_work", task="checkout", goal="Checkout")
        self.assertIn("Another window is open on this same task", self.window().call("start_work", task="checkout")[0])

    def test_requests_the_agent_must_correct(self):
        window = self.window()
        for tool, arguments, expected in (
            ("save_progress", {"note": "x", "next_step": "y"}, "Call start_work first"),
            ("read_messages", {}, "Call start_work first"),
            ("start_work", {"task": "checkout"}, "say its goal"),
            ("start_work", {"task": "  "}, "task is required"),
            ("start_work", {"task": "all", "goal": "x"}, "short name"),
            ("start_work", {"task": "checkout", "goal": 5}, "goal must be text"),
            ("start_work", {"task": "checkout", "goal": "x", "repos": "shop"}, "repos must be a list"),
            ("see_board", {"task": "missing"}, "No task called missing"),
            ("fly", {}, "No tool called fly"),
        ):
            text, failed = window.call(tool, **arguments)
            self.assertTrue(failed, tool)
            self.assertIn(expected, text)
        window.call("start_work", task="checkout", goal="Checkout")
        for tool, arguments, expected in (
            ("save_progress", {"note": "x", "next_step": "y", "status": "maybe"}, "status must be"),
            ("save_progress", {"note": "x" * 2001, "next_step": "y"}, "over 2000"),
            ("send_message", {"to": "nobody", "text": "hi"}, "No task called nobody"),
        ):
            text, failed = window.call(tool, **arguments)
            self.assertTrue(failed, tool)
            self.assertIn(expected, text)

    def test_secrets_are_not_saved(self):
        window = self.window()
        window.call("start_work", task="checkout", goal="Checkout")
        for note in ("mongodb://root:hunter22@host/db", "PASSWORD=hunter2222", '"api_key": "abcdef123"', "-----BEGIN RSA PRIVATE KEY-----"):
            text, failed = window.call("save_progress", note=note, next_step="none")
            self.assertTrue(failed, note)
            self.assertNotIn("hunter", text)
        self.assertFalse(window.call("save_progress", note="Password screen fixed; token expiry is 1 hour", next_step="none")[1])

    def test_windows_saving_together_lose_nothing(self):
        windows = [self.window() for _ in range(6)]
        for number, window in enumerate(windows):
            window.call("start_work", task=f"task {number}", goal="Load")
        request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": {"name": "save_progress", "arguments": {"note": "step", "next_step": "more"}}}
        for _ in range(25):
            for window in windows:
                window.send(json.dumps(request))
        for window in windows:
            for _ in range(25):
                self.assertFalse(json.loads(window.process.stdout.readline())["result"]["isError"])
        for number in range(6):
            self.assertIn("(25 of 25)", windows[0].call("see_board", task=f"task {number}")[0])

    def test_bad_line_and_notification_do_not_stop_the_server(self):
        window = self.window()
        window.send("not json")
        self.assertEqual(json.loads(window.process.stdout.readline())["error"]["code"], -32700)
        window.send(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(window.request("resources/list")["error"]["code"], -32601)
        self.assertEqual(len(window.request("tools/list")["result"]["tools"]), 5)

    def run_board(self, *arguments):
        return subprocess.run([sys.executable, BOARD, *arguments], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "AGENT_BOARD_DB": self.path})

    def test_progress_is_pushed_and_a_failed_push_is_shown(self):
        window = self.window()
        window.call("start_work", task="checkout", goal="Checkout", repos=["shop-api"])
        folder = Path(self.path).parent
        git = lambda *arguments: subprocess.run(["git", *arguments], check=True, capture_output=True, text=True).stdout
        git("init", "--quiet", "--bare", str(folder / "remote"))
        git("init", "--quiet", "-b", "log", str(folder / "pages"))
        for setting, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("core.hooksPath", "/dev/null")):
            git("-C", str(folder / "pages"), "config", setting, value)
        git("-C", str(folder / "pages"), "remote", "add", "origin", str(folder / "missing"))
        window.call("save_progress", note="Form built\nand tested", next_step="the user tests")
        self.assertIn("were not pushed", self.run_board("publish").stderr)
        self.assertIn("GitHub pages are behind", self.run_board("show").stdout)
        git("-C", str(folder / "pages"), "remote", "set-url", "origin", str(folder / "remote"))
        self.assertEqual(self.run_board("publish").stdout, "Pushed.\n")
        self.assertNotIn("behind", self.run_board("show").stdout)
        page = git("-C", str(folder / "remote"), "show", "log:checkout.md")
        for expected in ("Form built and tested", "Next: the user tests", "shop-api"):
            self.assertIn(expected, page)
        self.assertIn("[checkout](checkout.md)", git("-C", str(folder / "remote"), "show", "log:README.md"))

    def test_start_notice_for_both_agents(self):
        self.window().call("start_work", task="checkout", goal="Checkout")
        self.assertIn("- checkout [working] Checkout", self.run_board("start").stdout)
        steps = json.loads(self.run_board("start", "--json").stdout)["injectSteps"]
        self.assertIn("- checkout [working]", steps[0]["systemMessage"]["systemMessage"])

    def test_file_is_private_and_readable_by_the_user(self):
        window = self.window()
        window.call("start_work", task="checkout", goal="Checkout")
        window.call("save_progress", note="Done", next_step="", status="done")
        window.call("save_progress", note="Done", next_step="none", status="done")
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        shown = subprocess.run([sys.executable, BOARD, "show"], capture_output=True, text=True, env={**os.environ, "AGENT_BOARD_DB": self.path})
        self.assertIn("Finished lately:\n- checkout: Checkout", shown.stdout)


if __name__ == "__main__":
    unittest.main()
