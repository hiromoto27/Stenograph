import json
import time

from stenograph.config import Settings
from stenograph.db import Database
from stenograph.memory import ask, current, generate, history, retrieve


def test_persistent_questions_and_stale_sources(tmp_path):
    db = Database(tmp_path/"db")
    mid = db.new_meeting("Заказчик")
    db.add_text(mid, "Объект 2326: срок — пятница.\nОбъект 23260: срок — суббота.")
    chat = ask(db, Settings(), None, [], "Что по 2326?", quotes=True)
    db = Database(tmp_path/"db")
    ask(db, Settings(), chat, [], "А срок?", quotes=True)
    rows = history(db, chat)
    assert len(rows) == 2
    claims = json.loads(rows[-1]["answer"])["claims"]
    assert len(claims) == 1 and "пятница" in claims[0]["quote"]
    db.correct_segment(claims[0]["source"]["ref_id"], "Срок перенесён")
    assert not current(db, claims[0]["source"])
    db.execute("DELETE FROM chats WHERE id=?", (chat,))
    assert not history(db, chat) and db.segments(mid)


def test_comparison_balanced_and_rejects_forged_quotes(tmp_path):
    db = Database(tmp_path/"db")
    a,b,c = [db.new_meeting(t) for t in ("До","После","Иное")]
    for mid in (a,b,c):
        db.add_text(mid, ("Срок согласован "+str(mid)+"\n")*20)
    sources = retrieve(db,"Сравни сроки",[a,b])
    assert [s["meeting_id"] for s in sources] == [a]*6+[b]*6

    class Model:
        model = "test"

        def request(self, path, body):
            return {"message":{"content": json.dumps({"claims":[
                dict(text="Первый",source=1,quote="Срок согласован 1"),
                dict(text="Второй",source=7,quote="Срок согласован 2"),
                dict(text="Подмена",source=8,quote="Срок согласован 1"),
                dict(text="Подмена",source=0,quote="Срок согласован 2")]})}}
    assert [c["text"] for c in generate(Model(),"Сравни",sources,[],True)] == ["Первый","Второй"]


def test_missing_model_fallback_and_live_task_state(tmp_path,monkeypatch):
    db = Database(tmp_path/"db")
    tid = db.save_task(None,None,"Монтаж 2326","Проверить связь","Анна",None,None,"open")
    monkeypatch.setattr("stenograph.memory.LocalLLM.check", lambda self: (_ for _ in ()).throw(OSError()))
    chat = ask(db,Settings(),None,[],"Монтаж 2326")
    answer = json.loads(history(db,chat)[0]["answer"])
    assert "недоступен" in answer["warning"]
    src = answer["claims"][0]["source"]
    db.finish_task(tid)
    assert not current(db, src)
    assert "выполнена" in retrieve(db,"Монтаж 2326")[0]["excerpt"]


def test_chat_gui(tmp_path):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QUrl
    from stenograph.app import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow(tmp_path,False)
    mid = w.db.new_meeting("Пуск")
    w.db.add_text(mid,"Объект 2326: кабель подключат завтра.")
    w.show()
    w.nav.setCurrentRow(8)
    app.processEvents()
    chat = w.chat
    chat.quotes.setChecked(True)
    chat.input.setText("Что по 2326?")
    chat.send_button.click()
    deadline = time.monotonic()+5
    while chat.busy() and time.monotonic()<deadline:
        app.processEvents()
        time.sleep(.01)
    assert not chat.busy() and "кабель" in chat.transcript.toPlainText()
    chat.open_link(QUrl("ref:0"))
    assert w.mid == mid and w.transcript.currentRow() == 0
    w.timer.stop()
    w.tray.hide()
    w.hide()
    w.deleteLater()
    app.processEvents()
