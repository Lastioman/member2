import flet as ft
import json
import random
import os
import asyncio
import csv
from datetime import datetime, timedelta, date

EBBINGHAUS_DAYS = [1, 2, 4, 7, 15, 30]
EBBINGHAUS_MINUTES = [1, 3, 8, 20, 60, 180]
DAILY_NEW_LIMIT = 20
RECENT_LEN = 5
RECENT_WINDOW = 3

def safe_write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)

def load_json(filename, default):
    if os.path.exists(filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return default
    return default

async def main(page: ft.Page):
    page.title = "单词记忆"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 20
    page.scroll = ft.ScrollMode.AUTO

    storage_dir = os.environ.get("FLET_APP_STORAGE_DATA", os.path.dirname(os.path.abspath(__file__)))
    bank_path = os.path.join(storage_dir, "wordbank.json")
    data_path = os.path.join(storage_dir, "word_memory_data.json")
    stats_path = os.path.join(storage_dir, "study_stats.json")

    app_state = {"demo_mode": False, "intervals": EBBINGHAUS_DAYS}
    
    global WORDS
    if not os.path.exists(bank_path):
        sample = {"abandon": "放弃", "benefit": "益处；使受益", "cautious": "谨慎的", "diverse": "多样的"}
        safe_write_json(bank_path, sample)
    WORDS = load_json(bank_path, {})
    
    def new_skill_record():
        now = datetime.now().isoformat()
        return {"level": 0, "next_review": now, "wrong": 0, "right": 0, "recent": [], "introduced": False, "introduced_date": ""}

    def new_record():
        return {"meaning": new_skill_record(), "spelling": new_skill_record()}

    def load_data():
        raw = load_json(data_path, {})
        for w in WORDS:
            if w not in raw or not isinstance(raw[w], dict) or "meaning" not in raw[w]:
                raw[w] = new_record()
            else:
                for skill in ("meaning", "spelling"):
                    if skill not in raw[w]: raw[w][skill] = new_skill_record()
                    raw[w][skill].setdefault("recent", [])
                    raw[w][skill].setdefault("level", 0)
                    raw[w][skill].setdefault("right", 0)
                    raw[w][skill].setdefault("wrong", 0)
                    raw[w][skill].setdefault("introduced", False)
                    raw[w][skill].setdefault("introduced_date", "")
                    raw[w][skill].setdefault("next_review", datetime.now().isoformat())
        return raw

    def load_stats():
        stats = load_json(stats_path, {})
        stats.setdefault("checkins", {})
        stats.setdefault("daily_counts", {})
        stats.setdefault("new_words", {})
        stats.setdefault("new_limit", {})
        return stats

    data = load_data()
    stats = load_stats()

    def today_str(): return date.today().isoformat()

    def today_new_limit():
        base = DAILY_NEW_LIMIT
        bonus = stats.get("new_limit", {}).get(today_str(), 0)
        try: bonus = int(bonus)
        except: bonus = 0
        return base + max(0, bonus)

    def record_study(skill, correct):
        t = today_str()
        stats["checkins"][t] = True
        dc = stats["daily_counts"].setdefault(t, {"meaning": 0, "spelling": 0, "right": 0, "wrong": 0})
        dc[skill] += 1
        dc["right" if correct else "wrong"] += 1
        safe_write_json(stats_path, stats)

    def record_new_word():
        t = today_str()
        stats["new_words"][t] = stats["new_words"].get(t, 0) + 1
        safe_write_json(stats_path, stats)

    def schedule(word, skill, correct):
        rec = data[word][skill]
        recent = rec.setdefault("recent", [])
        max_level = len(app_state["intervals"])

        recent.append(correct)
        recent[:] = recent[-RECENT_LEN:]
        last = recent[-RECENT_WINDOW:]
        wrong_in_window = last.count(False)

        if correct:
            rec["right"] += 1
            delta_level = 0 if wrong_in_window >= 1 else 1
            rec["level"] = min(rec["level"] + delta_level, max_level)
            amount = app_state["intervals"][0] if rec["level"] == 0 else app_state["intervals"][rec["level"] - 1]
            delta = timedelta(minutes=amount) if app_state["demo_mode"] else timedelta(days=amount)
        else:
            rec["wrong"] += 1
            drop = 2 if wrong_in_window >= 2 else 1
            rec["level"] = max(rec["level"] - drop, 0)
            delta = timedelta(minutes=0) if app_state["demo_mode"] else timedelta(days=0)

        rec["next_review"] = (datetime.now() + delta).isoformat()
        safe_write_json(data_path, data)

    def due_words(skill):
        now = datetime.now()
        due = []
        for w in WORDS:
            rec = data[w][skill]
            if not rec.get("introduced"): continue
            try:
                nr = datetime.fromisoformat(rec["next_review"])
            except Exception: nr = now
            if nr <= now: due.append(w)
        return due

    def due_count(skill): return len(due_words(skill))
    
    # 错词定义：只统计近期有过错误记录，且等级还没到 L6（满级）的词
    def wrong_words(skill):
        return [w for w in WORDS if data[w][skill].get("introduced") and data[w][skill].get("wrong", 0) > 0 and data[w][skill]["level"] < 6]

    def mastery_distribution(skill):
        dist = {i: 0 for i in range(len(app_state["intervals"]) + 1)}
        for w in WORDS:
            rec = data[w][skill]
            if not rec.get("introduced"): dist[0] += 1
            else: dist[rec["level"]] = dist.get(rec["level"], 0) + 1
        return dist

    # ========== 智能推荐算法 ==========
    def recommend():
        t = today_str()
        checked = stats.get("checkins", {}).get(t, False)
        due_m, due_s = due_count("meaning"), due_count("spelling")
        new_m = sum(1 for w in WORDS if not data[w]["meaning"].get("introduced"))
        new_s = sum(1 for w in WORDS if not data[w]["spelling"].get("introduced"))
        
        used_new = len([w for w in WORDS if data[w]["meaning"].get("introduced_date") == t or data[w]["spelling"].get("introduced_date") == t])
        limit = today_new_limit()
        remain_new = max(0, limit - used_new)
        
        dist_m = mastery_distribution("meaning")
        dist_s = mastery_distribution("spelling")
        
        # 【核心修复】：把 L4(7天)、L5(15天)、L6(30天) 都算作掌握，不再只看最后两级
        mastered_m = dist_m[4] + dist_m[5] + dist_m[6]
        mastered_s = dist_s[4] + dist_s[5] + dist_s[6]
        
        short_threshold = max(2, int(len(WORDS) * 0.1))

        if due_m + due_s > 0:
            if due_m >= due_s and due_m > 0:
                return "meaning", f"看词选义（{due_m} 个到期）", f"选义有 {due_m} 个词到达复习节点", False
            return "spelling", f"拼写默写（{due_s} 个到期）", f"拼写有 {due_s} 个词到达复习节点", False

        dc = stats.get("daily_counts", {}).get(t, {})
        if not checked and not dc.get("meaning") and not dc.get("spelling"):
            return "both", "两者都练", "今天还没有练习记录，先完成一组可自动打卡", False

        if mastered_m > mastered_s + short_threshold:
            tag = "" if due_s > 0 else "（提前复习）"
            reason = f"选义已掌握 {mastered_m} 词，拼写仅 {mastered_s} 词，拼写是短板"
            return "spelling", f"只拼写默写{tag}", reason, (due_s == 0)

        if mastered_s > mastered_m + short_threshold:
            tag = "" if due_m > 0 else "（提前复习）"
            reason = f"拼写已掌握 {mastered_s} 词，选义仅 {mastered_m} 词，选义是短板"
            return "meaning", f"只看词选义{tag}", reason, (due_m == 0)

        if remain_new > 0 and (new_m > 0 or new_s > 0):
            return "both", "推进新词", f"今天还可引入 {remain_new} 个新词（上限 {limit}）", False

        if checked:
            return "both", "两者都练（复习）", "今日已打卡且无到期任务，可回顾熟练度最低的词", True

        return "both", "两者都练", "没有到期任务，可提前复习熟练度最低的词", True

    # ========== 首页 ==========
    def show_home():
        page.controls.clear()
        t = today_str()
        checked = stats.get("checkins", {}).get(t, False)
        total = len(WORDS)
        dc = stats.get("daily_counts", {}).get(t, {"meaning": 0, "spelling": 0, "right": 0, "wrong": 0})
        today_total = dc["meaning"] + dc["spelling"]
        acc = (dc["right"] / today_total * 100) if today_total else 0
        
        used_new = len([w for w in WORDS if data[w]["meaning"].get("introduced_date") == t or data[w]["spelling"].get("introduced_date") == t])
        
        limit = today_new_limit()
        pending = len(load_json(os.path.join(storage_dir, "pending_tasks.json"), []))
        
        w_m = len(wrong_words("meaning"))
        w_s = len(wrong_words("spelling"))

        mode_tag = "演示" if app_state["demo_mode"] else "正式"
        rec_mode, rec_title, rec_reason, rec_early = recommend()
        
        def accept_recommend(e):
            skills = ["meaning", "spelling"] if rec_mode == "both" else [rec_mode]
            start_practice(skills, force_early=rec_early)

        page.add(
            ft.Column(
                controls=[
                    ft.Container(height=10), 
                    ft.Row([
                        ft.Text(f"单词记忆 · {mode_tag}", size=24, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE),
                        ft.IconButton(icon=ft.Icons.SETTINGS, on_click=lambda e: show_more())
                    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, width=350),
                    ft.Container(height=10),
                    ft.Container(
                        content=ft.Column([
                            ft.Text(f"{t}   {'✅ 已打卡' if checked else '⭕ 未打卡'}", size=16),
                            ft.Text(f"今日练习 {today_total} 次   正确率 {acc:.0f}%", size=16),
                            ft.Text(f"今日新词 {used_new}/{limit}", size=16),
                            ft.Text(f"到期：选义 {due_count('meaning')} / 拼写 {due_count('spelling')}", size=16),
                            ft.Text(f"错词：选义 {w_m} / 拼写 {w_s}", size=16, color=ft.Colors.RED if (w_m+w_s)>0 else ft.Colors.GREY),
                            ft.Text(f"未完成 {pending} 个", size=16, color=ft.Colors.RED if pending > 0 else ft.Colors.GREY),
                        ], spacing=8),
                        bgcolor=ft.Colors.BLUE_50, padding=15, border_radius=10, width=350
                    ),
                    ft.Container(height=10),
                    ft.Container(
                        content=ft.Column([
                            ft.Text(f"💡 智能建议：{rec_title}", size=18, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
                            ft.Text(rec_reason, size=14, color=ft.Colors.GREY_800),
                            ft.Button("接受建议，开始学习", width=300, bgcolor=ft.Colors.ORANGE_200, on_click=accept_recommend)
                        ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=10),
                        bgcolor=ft.Colors.ORANGE_50, padding=15, border_radius=10, width=350
                    ),
                    ft.Container(height=20),
                    ft.Button("自定义选义练习", width=350, height=45, on_click=lambda e: start_practice(["meaning"])),
                    ft.Container(height=10),
                    ft.Button("自定义拼写练习", width=350, height=45, on_click=lambda e: start_practice(["spelling"])),
                    ft.Container(height=10),
                    ft.Button("两者都练", width=350, height=45, bgcolor=ft.Colors.GREEN_100, on_click=lambda e: start_practice(["meaning", "spelling"])),
                    ft.Container(height=10),
                    ft.Button("错题本重练", width=350, height=45, bgcolor=ft.Colors.RED_50, on_click=lambda e: start_practice(["meaning", "spelling"], force_wrong=True)),
                    ft.Container(height=20),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )
        page.update()

    def start_practice(skills, force_wrong=False, force_early=False):
        tasks = build_tasks(skills, force_wrong, force_early)
        if not tasks:
            page.overlay.append(ft.SnackBar(ft.Text("没有符合条件需要练习的词。"), open=True))
            page.update()
            return
        build_tasks_ui(tasks)

    def build_tasks(skills, force_wrong=False, force_early=False):
        tasks = []
        if force_wrong:
            for skill in skills:
                for w in wrong_words(skill):
                    tasks.append([w, skill, "review"])
        elif force_early:
            for skill in skills:
                candidates = sorted([w for w in WORDS if data[w][skill].get("introduced")], key=lambda x: data[x][skill]["level"])
                for w in candidates[:5]:
                    tasks.append([w, skill, "review"])
        else:
            for skill in skills:
                for w in due_words(skill):
                    tasks.append([w, skill, "review"])
            used = stats.get("new_words", {}).get(today_str(), 0)
            remain = max(0, today_new_limit() - used)
            if remain > 0 and skills:
                candidates = [w for w in WORDS if any(not data[w][s].get("introduced") for s in skills)]
                random.shuffle(candidates)
                picked = candidates[:remain]
                for w in picked:
                    for s in skills:
                        if not data[w][s].get("introduced"):
                            tasks.append([w, s, "new"])
        return tasks

    # ========== 任务执行页面 ==========
    def build_tasks_ui(initial_tasks):
        page.controls.clear()
        tasks = [list(t) for t in initial_tasks]
        random.shuffle(tasks)
        
        state = {"tasks": tasks, "current_idx": 0, "has_answered": False, "current_word": "", "current_skill": "", "current_kind": ""}
        progress_text = ft.Text("", size=16, color=ft.Colors.GREY)
        
        top_bar = ft.Row([
            ft.IconButton(icon=ft.Icons.ARROW_BACK, on_click=lambda e: save_and_quit()),
            ft.Text("学习进度", size=20, weight=ft.FontWeight.BOLD),
            progress_text
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, width=350)

        word_text = ft.Text("", size=40, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE, text_align=ft.TextAlign.CENTER)
        teaching_text = ft.Text("", size=20, color=ft.Colors.GREY, visible=False, text_align=ft.TextAlign.CENTER)
        feedback_text = ft.Text("", size=20, weight=ft.FontWeight.BOLD)
        options_col = ft.Column(spacing=10, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        
        spelling_input = ft.TextField(
            label="请输入单词", width=350, text_size=20, visible=False,
            autofocus=True, multiline=False, on_submit=lambda e: submit_spelling(),
            capitalization=ft.TextCapitalization.NONE, autocorrect=False
        )
        submit_btn = ft.Button("提交", width=350, on_click=lambda e: submit_spelling(), visible=False)

        async def delayed_next():
            await asyncio.sleep(1.2)
            next_task()

        def load_task():
            if state["current_idx"] >= len(state["tasks"]):
                word_text.value = "🎉 任务完成！"
                teaching_text.visible = False
                options_col.controls.clear()
                feedback_text.value = ""
                progress_text.value = "Done"
                safe_write_json(os.path.join(storage_dir, "pending_tasks.json"), [])
                page.update()
                return
                
            task = state["tasks"][state["current_idx"]]
            word, skill, kind = task
            state["current_word"], state["current_skill"], state["current_kind"] = word, skill, kind
            state["has_answered"] = False
            
            progress_text.value = f"[{state['current_idx']+1}/{len(state['tasks'])}]"
            feedback_text.value = ""
            spelling_input.value = ""
            spelling_input.disabled = False
            submit_btn.disabled = False
            
            if kind == "new" and not data[word][skill].get("introduced"):
                word_text.value = f"{word}"
                teaching_text.value = f"{WORDS[word]}\n\n认识吗？"
                teaching_text.visible = True
                options_col.controls.clear()
                options_col.controls.append(ft.Button("认识", width=350, bgcolor=ft.Colors.GREEN_100, on_click=lambda e: after_teaching(True)))
                options_col.controls.append(ft.Button("不认识", width=350, bgcolor=ft.Colors.RED_100, on_click=lambda e: after_teaching(False)))
                spelling_input.visible = False
                submit_btn.visible = False
                page.update()
            else:
                show_question()

        def after_teaching(known):
            teaching_text.visible = False
            if known:
                rec = data[state["current_word"]][state["current_skill"]]
                rec["level"] = len(app_state["intervals"])
                rec["recent"] = []
                rec["wrong"] = 0
                amount = app_state["intervals"][-1]
                delta = timedelta(minutes=amount) if app_state["demo_mode"] else timedelta(days=amount)
                rec["next_review"] = (datetime.now() + delta).isoformat()
                mark_introduced()
                next_task()
            else:
                show_question()

        def show_question():
            word, skill = state["current_word"], state["current_skill"]
            options_col.controls.clear()
            spelling_input.visible = False
            submit_btn.visible = False
            
            if skill == "meaning":
                word_text.value = f"{word}"
                teaching_text.visible = False
                meaning = WORDS[word]
                others = [WORDS[w] for w in WORDS if w != word]
                random.shuffle(others)
                options = [meaning] + others[:3]
                random.shuffle(options)
                for opt in options:
                    options_col.controls.append(ft.Button(opt, on_click=lambda e, selected=opt: check_answer(selected), width=350))
            else:
                word_text.value = f"请拼写："
                teaching_text.value = f"提示：{WORDS[word]}"
                teaching_text.visible = True
                spelling_input.visible = True
                submit_btn.visible = True
            page.update()

        def check_answer(selected):
            if state["has_answered"]: return
            state["has_answered"] = True
            word, skill = state["current_word"], state["current_skill"]
            correct_meaning = WORDS[word]
            for btn in options_col.controls: btn.disabled = True
                
            if selected == correct_meaning:
                feedback_text.value, feedback_text.color = "✓ 正确！", ft.Colors.GREEN
                schedule(word, skill, True)
                record_study(skill, True)
            else:
                feedback_text.value, feedback_text.color = f"✗ 错误！正确答案是：{correct_meaning}", ft.Colors.RED
                schedule(word, skill, False)
                record_study(skill, False)
                
            mark_introduced()
            page.update()
            page.run_task(delayed_next)

        def submit_spelling(e=None):
            if state["has_answered"]: return
            selected = spelling_input.value.strip().lower()
            correct = state["current_word"].lower()
            state["has_answered"] = True
            spelling_input.disabled, submit_btn.disabled = True, True
            word, skill = state["current_word"], state["current_skill"]
            
            if selected == correct:
                feedback_text.value, feedback_text.color = "✓ 拼写正确！", ft.Colors.GREEN
                schedule(word, skill, True)
                record_study(skill, True)
            else:
                feedback_text.value, feedback_text.color = f"✗ 拼写错误！正确拼写：{state['current_word']}", ft.Colors.RED
                schedule(word, skill, False)
                record_study(skill, False)
                
            mark_introduced()
            page.update()
            page.run_task(delayed_next)

        def mark_introduced():
            word, skill = state["current_word"], state["current_skill"]
            if state["current_kind"] == "new" and not data[word][skill].get("introduced"):
                data[word][skill]["introduced"] = True
                data[word][skill]["introduced_date"] = today_str()
                other = "spelling" if skill == "meaning" else "meaning"
                if not data[word][other].get("introduced"): record_new_word()
                safe_write_json(data_path, data)

        def next_task():
            state["current_idx"] += 1
            load_task()

        def save_and_quit():
            safe_write_json(os.path.join(storage_dir, "pending_tasks.json"), state["tasks"][state["current_idx"]:])
            show_home()

        page.add(
            ft.Column(
                controls=[
                    top_bar, ft.Divider(), word_text, teaching_text, ft.Container(height=20),
                    options_col, spelling_input, submit_btn, ft.Container(height=20), feedback_text,
                    ft.Container(height=20)
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER
            )
        )
        page.update()
        load_task()

    def show_more():
        page.controls.clear()
        top_bar = ft.Row([
            ft.IconButton(icon=ft.Icons.ARROW_BACK, on_click=lambda e: show_home()),
            ft.Text("设置与数据", size=20, weight=ft.FontWeight.BOLD),
        ], width=350)

        def toggle_demo(e):
            app_state["demo_mode"] = not app_state["demo_mode"]
            app_state["intervals"] = EBBINGHAUS_MINUTES if app_state["demo_mode"] else EBBINGHAUS_DAYS
            show_more()
            
        demo_text = "关闭演示模式 (当前：分钟级)" if app_state["demo_mode"] else "开启演示模式 (当前：天级)"
        
        def export_data(e):
            path = os.path.join(storage_dir, "progress_export.csv")
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["word", "meaning", "meaning_level", "meaning_next_review", "meaning_right", "meaning_wrong", "meaning_recent", "spelling_level", "spelling_next_review", "spelling_right", "spelling_wrong", "spelling_recent", "introduced_meaning", "introduced_spelling"])
                    for w in WORDS:
                        m, s = data[w]["meaning"], data[w]["spelling"]
                        writer.writerow([w, WORDS[w], m["level"], m["next_review"], m["right"], m["wrong"], "".join("1" if x else "0" for x in m.get("recent", [])), s["level"], s["next_review"], s["right"], s["wrong"], "".join("1" if x else "0" for x in s.get("recent", [])), "1" if m.get("introduced") else "0", "1" if s.get("introduced") else "0"])
                page.overlay.append(ft.SnackBar(ft.Text(f"已导出到：{path}"), open=True)); page.update()
            except Exception as ex:
                page.overlay.append(ft.SnackBar(ft.Text(f"导出失败：{ex}"), open=True)); page.update()

        def import_words(e):
            page.controls.clear()
            top_bar2 = ft.Row([
                ft.IconButton(icon=ft.Icons.ARROW_BACK, on_click=lambda e: show_more()),
                ft.Text("导入词库", size=20, weight=ft.FontWeight.BOLD),
            ], width=350)
            
            txt_input = ft.TextField(label="格式：单词,释义 (每行一个)", multiline=True, min_lines=10, max_lines=15, width=350)
            
            def do_import(e):
                lines = txt_input.value.split("\n")
                new_bank = {}
                for line in lines:
                    if not line.strip(): continue
                    parts = line.split(",")
                    if len(parts) >= 2:
                        new_bank[parts[0].strip()] = parts[1].strip()
                
                if new_bank:
                    global WORDS, data
                    WORDS = new_bank
                    safe_write_json(bank_path, WORDS)
                    data = load_data()
                    safe_write_json(data_path, data)
                    page.overlay.append(ft.SnackBar(ft.Text(f"成功导入 {len(WORDS)} 个单词！"), open=True))
                    show_more()
                else:
                    page.overlay.append(ft.SnackBar(ft.Text("格式有误，请用逗号分隔。"), open=True))
                    page.update()

            page.add(
                ft.Column([
                    top_bar2, ft.Divider(),
                    ft.Text("复制你的词库文本粘贴到下方（逗号分隔）：", size=16),
                    txt_input,
                    ft.Button("开始导入", on_click=do_import, width=350),
                ], horizontal_alignment=ft.CrossAxisAlignment.CENTER)
            )
            page.update()

        def reset_all(e):
            nonlocal data, stats
            data = {w: new_record() for w in WORDS}
            stats = {"checkins": {}, "daily_counts": {}, "new_words": {}, "new_limit": {}}
            safe_write_json(data_path, data)
            safe_write_json(stats_path, stats)
            if os.path.exists(os.path.join(storage_dir, "pending_tasks.json")):
                os.remove(os.path.join(storage_dir, "pending_tasks.json"))
            show_home()

        page.add(
            ft.Column(
                controls=[
                    top_bar, ft.Divider(),
                    ft.ListTile(leading=ft.Icon(ft.Icons.TIMER), title=ft.Text(demo_text), on_click=toggle_demo),
                    ft.ListTile(leading=ft.Icon(ft.Icons.UPLOAD_FILE), title=ft.Text("导入词库(粘贴文本)"), on_click=import_words),
                    ft.ListTile(leading=ft.Icon(ft.Icons.DOWNLOAD), title=ft.Text("导出进度为 CSV"), on_click=export_data),
                    ft.ListTile(leading=ft.Icon(ft.Icons.BAR_CHART), title=ft.Text("查看详细进度"), on_click=lambda e: show_detail()),
                    ft.Divider(),
                    ft.ListTile(leading=ft.Icon(ft.Icons.DELETE_FOREVER, color=ft.Colors.RED), title=ft.Text("重置所有数据", color=ft.Colors.RED), on_click=reset_all),
                ]
            )
        )
        page.update()

    def show_detail():
        page.controls.clear()
        top_bar = ft.Row([
            ft.IconButton(icon=ft.Icons.ARROW_BACK, on_click=lambda e: show_more()),
            ft.Text("详细进度", size=20, weight=ft.FontWeight.BOLD),
        ], width=350)
        
        content = [top_bar, ft.Divider()]
        total = len(WORDS)
        for skill, label in (("meaning", "看词选义"), ("spelling", "拼写默写")):
            dist = mastery_distribution(skill)
            content.append(ft.Text(f"【{label}】", size=18, weight=ft.FontWeight.BOLD))
            for lv in range(len(app_state["intervals"]) + 1):
                n = dist.get(lv, 0)
                node = "未引入" if lv == 0 else f"{app_state['intervals'][lv-1]} {'分钟' if app_state['demo_mode'] else '天'}节点"
                content.append(ft.Text(f"L{lv} ({node}): {n} 词"))
            content.append(ft.Container(height=10))
            
        t = today_str()
        dc = stats.get("daily_counts", {}).get(t, {"meaning": 0, "spelling": 0, "right": 0, "wrong": 0})
        content.append(ft.Text("【今日】", size=18, weight=ft.FontWeight.BOLD))
        content.append(ft.Text(f"选义 {dc['meaning']} 次，拼写 {dc['spelling']} 次，正确 {dc['right']}，错误 {dc['wrong']}"))
        
        content.append(ft.Text("\n【历史打卡】", size=18, weight=ft.FontWeight.BOLD))
        for d, ok in sorted(stats.get("checkins", {}).items()):
            content.append(ft.Text(f"{d}  {'✅' if ok else '⬜'}"))

        page.add(ft.Column(controls=content))
        page.update()

    show_home()

if __name__ == "__main__":
    ft.run(main)
