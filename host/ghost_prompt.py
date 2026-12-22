"""Contextual ghost prompt derivation when live desktop composer ghost text is unavailable."""
from __future__ import annotations

import re


def clean_ghost_fragment(text: str) -> str:
    s = re.sub(r"[`*_~]+", "", text or "")
    s = re.sub(r"^\s*[-*•>\d.)、]+\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" \t\r\n，,、。.;；:：!！?？")
    return s


def derive_ghost_prompt(
    lifecycle: str,
    reply_tail: str = "",
    latest_step: str = "",
) -> str:
    """Derive a contextual, actionable ghost prompt when live desktop ghost text is unavailable."""
    lc = (lifecycle or "idle").strip().lower()
    tail = (reply_tail or "").strip()

    if lc == "waiting_approval":
        return "批准并继续执行"
    if lc == "interrupted":
        return "继续刚才中断的任务"
    if lc == "running":
        return ""

    if tail:
        closing = tail[-420:]
        closing_clean = re.sub(r"[`*_~]+", "", closing)
        closing_low = closing_clean.lower()

        # 1. Explicit option/plan comparison or recommendation (e.g. 方案 A vs 方案 B)
        if re.search(r"方案\s*[A1]|选项\s*[A1]", closing_clean):
            if re.search(r"方案\s*[B2]|选项\s*[B2]|倾向|选择|推荐|执行", closing_clean):
                return "按方案 A 继续执行"

        # 2. Extract the last concrete closing question (Chinese) and turn it into a natural reply
        zh_q_matches = list(
            re.finditer(
                r"(?:需要我|要我|要不要|是否需要|是否要|是否|想让我|希望我|可以)(?:现在|直接|顺便)?(帮[你您]|为您)?([^？?\n。！!；;]{2,34})[？?]",
                closing_clean,
            )
        )
        if zh_q_matches:
            m = zh_q_matches[-1]
            helper = "帮我" if m.group(1) else ""
            action = clean_ghost_fragment(m.group(2))
            action = re.sub(r"^[我你您]+", "", action).strip()
            action = re.sub(r"(?:吗|呢|么|嘛|吧|不|好吗|可以吗|行吗)$", "", action).strip()
            if len(action) >= 3 and action not in ("这样", "这么做", "那样", "这么改"):
                if action.startswith(("帮我", "继续", "顺便", "直接")):
                    return f"好的，{action}"
                return f"好的，{helper}{action}"

        # 3. Extract the last concrete closing question (English)
        en_q_matches = list(
            re.finditer(
                r"(?:would you like me to|should i|want me to|do you want me to|shall i)\s+([^?\n.!]{4,64})\?",
                closing_low,
            )
        )
        if en_q_matches:
            start, end = en_q_matches[-1].span(1)
            action_en = clean_ghost_fragment(closing_clean[start:end])
            if len(action_en) >= 4:
                return f"Yes, please {action_en}"

        # 4. Explicit confirmation question at the end
        if re.search(
            r"(?:你觉得怎么样|觉得如何|这样可以吗|没问题吧|按这个(?:方案|思路)?(?:继续|执行)吗|确认后)[？?]?$",
            closing_clean.strip(),
        ):
            return "没问题，按这个方案继续"

        # 5. Explicit "下一步 / 建议" concrete action line
        next_m = re.search(
            r"(?:建议下一步|下一步建议|下一步(?:可以)?|接下来(?:可以)?)[：:]\s*([^\n。！？!?]{4,36})",
            closing_clean,
        )
        if next_m:
            act = clean_ghost_fragment(next_m.group(1))
            if len(act) >= 4:
                return f"好的，{act}"

        # 6. Targeted contextual cues from real closing replies (even without a '?' mark)
        if re.search(r"[？?]\s*$", closing_clean.strip()):
            if re.search(r"安装到|编译|打包|apk|手机", closing_low):
                return "好的，编译并安装到手机上"
            if re.search(r"提交|commit|push|推送|pr", closing_low):
                return "好的，帮我提交更改"
            if re.search(r"测试|test|验证|回归", closing_low):
                return "好的，帮我运行测试并验证"
            if re.search(r"推荐|建议|优先|首选", closing_clean):
                return "按你推荐的方案继续"

        if re.search(r"扫码|实机|验证码|确认.{0,8}(?:能否|是否)|打开.{0,8}试试|在.{0,8}里.{0,6}一次", closing_clean):
            return "我刚实测确认完了，帮我继续下一步"
        if re.search(r"发.{0,6}截图|发给我|把.{0,10}发|配对码", closing_clean):
            return "我把截图和信息发你，帮我继续排查"
        if re.search(r"预览地址|下载地址|已构建|已安装|均可访问|可以访问|打开即可", closing_clean):
            return "我看过了，效果没问题，继续下一步"
        if re.search(r"需要的话|将来你要是|也可以.{0,6}帮|之后说一声|回头.{0,4}再", closing_clean):
            return "好的，帮我把这个也一起处理掉"
        if re.search(r"暂停|阻塞|未能|无法|失败|报错|error|fail", closing_low):
            return "帮我排查原因并给出修复方案"
        if re.search(r"已修复|已完成|已更新|已提交|测试通过|all .* pass|tests? pass", closing_low):
            return "好的，帮我检查一下边界情况并收尾"

    if lc == "waiting_answer":
        return "按你推荐的方案继续"
    if lc == "succeeded":
        if latest_step and any(k in latest_step.lower() for k in ("error", "fail", "失败")):
            return "帮我排查这个错误并修复"
        return "继续推进下一步，完成后告诉我结果"
    return ""
