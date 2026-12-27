import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ark import hud_followup, portable
from ark import paired_view as pv
from ark import role_swap as swap


def answer(spot, wait=False):
    spatial = dict(
        frame_id=1,
        reason="候选说明",
        candidates=[dict(operator="讯使", tile=spot, direction="left")],
    )
    resource = dict(frame_id=1, reason="费用说明", reserve=0, wait=wait, priority=["讯使"])
    action = (
        dict(frame_id=1, type="wait")
        if wait
        else dict(frame_id=1, type="deploy", **spatial["candidates"][0])
    )
    return dict(
        trace=dict(
            ok=True, roles=dict(spatial=dict(answer=spatial), resource=dict(answer=resource))
        ),
        action=action,
    )


class TestCourseViews(unittest.TestCase):
    def setUp(self):
        tiles = [[2, 2], [2, 3]]
        self.obs = dict(
            frame_id=1,
            state=dict(
                cost=15,
                occupied=[],
                cards=[
                    dict(name="讯使", cost=10, available=True),
                    dict(name="蛇屠箱", cost=17, available=True),
                ],
            ),
            board=dict(
                legal={"讯使": tiles, "蛇屠箱": tiles},
                directions=[dict(tile=t, direction="left") for t in tiles],
            ),
        )

    def test_only_spatial_swap_reproduces_D(self):
        result = swap.mix(self.obs, dict(C=answer([2, 2]), D=answer([2, 3])))
        self.assertEqual(result["category"], "只换空间可复现")
        self.assertEqual(len(result["options"]), 2)
        self.assertNotEqual(result["cells"]["CC"], result["cells"]["DC"])
        self.assertEqual(result["cells"]["CC"], result["cells"]["CD"])

    def test_resource_wait_overrides_spatial_reply(self):
        result = swap.mix(self.obs, dict(C=answer([2, 2]), D=answer([2, 3], True)))
        self.assertEqual(result["category"], "只换费用可复现")
        self.assertEqual(result["cells"]["CD"]["type"], "wait")
        self.obs["state"]["occupied"].append([2, 3])
        self.assertEqual(len(swap.options(self.obs)), 1)

    def test_invalid_reply_remains_visible_and_excluded(self):
        pair = swap.mix(self.obs, dict(C=answer([2, 2]), D=dict(action=None, trace=dict(ok=False))))
        self.assertFalse(pair["cells"])
        self.assertEqual(swap.statistics([pair])["valid"], 0)
        self.assertEqual(pv.difference(None, {}), "请求异常")

    def test_cross_can_reveal_equal_endpoints(self):
        self.assertEqual(swap.label(dict(CC=1, DC=2, CD=1, DD=1)), "同结果但交叉变化")
        self.assertEqual(swap.label(dict(CC=1, DC=1, CD=1, DD=2)), "两侧单换均未复现")
        self.assertEqual(swap.label(dict(CC=1, DC=2, CD=2, DD=2)), "任一侧单换即可")

    def test_html_payload_cannot_break_out(self):
        data = {"cases": ["</script><script>alert(42)</script>&"]}
        html = pv.render(data)
        self.assertNotIn("<script>alert", html)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.html"
            path.write_text(html, encoding="utf-8")
            self.assertEqual(portable.load_payload(path, "source"), data)

    def test_time_window_uses_image_not_prediction(self):
        events = [dict(event="battle", t_ms=2000)]
        for i, ms in enumerate((50000, 56890, 57000, 71000, 117000, 147000)):
            events.append(dict(event="frame", t_ms=ms, image=f"{i}-view.png", sha256=str(i)))
        samples = list(hud_followup.pick(events))
        self.assertEqual([r["image"] for r in samples], ["2-view.png", "4-view.png"])
        del events[5]
        self.assertEqual(len(list(hud_followup.pick(events))), 1)
        self.assertEqual(list(hud_followup.pick([])), [])
