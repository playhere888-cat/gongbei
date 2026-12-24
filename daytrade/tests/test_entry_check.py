from dt import live

def test_checklist_text():
    t = live.Monitor._checklist()
    assert "進場前30秒檢查 0/6" in t and "連虧2停手" in t and "每檔只做第一筆" in t
    assert t.count("☐") == 6
