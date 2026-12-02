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


from app.ask import is_overview_question


@pytest.mark.parametrize("msg", ["What's in the database?", "what is in the database", "what is there in the database?",
                                 "what data do you have?", "which tables are there?", "what tables do you have",
                                 "describe the database", "show me the schema", "list tables", "database overview",
                                 "tell me about the data"])
def test_overview_detected(msg):
    assert is_overview_question(msg)


@pytest.mark.parametrize("msg", ["What is in order 5?", "what is the total revenue", "how many customers are there",
                                 "what products are in the premium tier?", "hi"])
def test_overview_not_triggered_by_normal_questions(msg):
    assert not is_overview_question(msg)
