import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import topic_watch as g

V = lambda i, t, c: {"id": i, "title": t, "channel": c}

class T(unittest.TestCase):
    def test_topic_and_announcement(self):
        prev = {"topics": {"map size": [1, 1]}, "watch_ids": ["old1"]}
        vids = [V(1, "Helicopter heist leak", "A"), V(2, "New helicopter heist details", "B"),
                V(3, "Helicopter heist explained", "C"), V(4, "map size compared", "A")]
        cur = {"topics": {k: list(v) for k, v in g.topic_counts(vids).items()},
               "watch": [V("old1", "Title Update 1.02 notes", "R"), V("n2", "Title Update 1.03 Patch Notes", "R"), V("n3", "Trailer 4", "R")]}
        topics, ann = g.diff(prev, cur, g.DEFAULT_CFG)
        self.assertTrue(any(t[0] == "helicopter heist" for t in topics))
        self.assertEqual([p["id"] for p in ann], ["n2"])

    def test_quiet(self):
        cur = {"topics": {"map size": [2, 2]}, "watch": []}
        self.assertEqual(g.diff({"topics": {"map size": [3, 2]}}, cur, g.DEFAULT_CFG), ([], []))

if __name__ == "__main__":
    unittest.main()
