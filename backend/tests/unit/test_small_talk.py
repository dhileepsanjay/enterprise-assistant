import pytest

from app.ask import small_talk_reply


@pytest.mark.parametrize("msg", ["hi", "Hi!", "hii", "hello", "Hello there", "hey", "good evening", "namaste",
                                 "help", "What can you do?", "who are you", "thanks", "Thank you!", "ok", "bye"])
def test_small_talk_detected(msg):
    assert small_talk_reply(msg)


@pytest.mark.parametrize("msg", ["hi, how many orders did Rahul Sharma place?", "Hello what is the refund window",
                                 "highest revenue city", "history of pending orders", "help me find pending orders",
                                 "How many customers are there?", "okay what is the shipping fee"])
def test_real_questions_are_not_small_talk(msg):
    assert small_talk_reply(msg) is None
