from Executive_Drive.Curriculum import (CurriculumRecord, QuizItem, QuizMaker, Stage,
                                        SyllabusPlanner, grade)


class LLM:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def json(self, prompt, system=None, **kw):
        self.prompts.append((prompt, system))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_planner_drops_covered_and_duplicate_topics_and_caps():
    from Executive_Drive.Curriculum.planner import TOPICS
    llm = LLM({"stage": "Sky", "goal": "Know the sky.",
               "topics": ["Moon", "moon", "Sun", "Tides"] + [f"T{i}" for i in range(20)]})
    st = SyllabusPlanner(llm).plan({"concepts": 3}, [{"stage": "s1", "topics": ["Tides"], "score": 1.0}])
    assert st.name == "Sky" and st.topics[:2] == ["Moon", "Sun"]
    assert "Tides" not in st.topics and len(st.topics) == TOPICS
    assert "learn next" in llm.prompts[0][1]


def test_planner_bad_output_is_none():
    for reply in ({}, [], {"topics": "Moon"}, {"topics": []}, RuntimeError("down")):
        assert SyllabusPlanner(LLM(reply)).plan({}, []) is None


def test_quiz_keeps_only_answers_found_in_the_facts():
    facts = ["The Moon is tidally locked to Earth.", "Tides come from the Moon's pull."]
    llm = LLM({"items": [{"question": "What is the Moon to Earth?", "answer": "tidally locked"},
                         {"question": "Invented?", "answer": "made of cheese"},
                         {"question": "x", "answer": "a"},
                         "junk"]})
    items = QuizMaker(llm).make("Moon", facts)
    assert items == [QuizItem("What is the Moon to Earth?", "tidally locked", facts[0])]
    assert QuizMaker(llm).make("Moon", []) == []


def test_grade_by_recall():
    item = QuizItem("q", "Tidally Locked")
    assert grade(item, ["(read in Wikipedia: X) The Moon is tidally locked."])
    assert not grade(item, ["nothing"]) and not grade(item, [])


def test_record_lifecycle_history_and_retention(tmp_path):
    r = CurriculumRecord(str(tmp_path / "c.sqlite"))
    s1 = r.start_stage(Stage("One", "g", ["Moon", "Sun"]))
    r.add_quiz(s1, [QuizItem("q1", "a1", "f1"), QuizItem("q2", "a2", "f2")])
    r.finish_stage(s1, facts=4, quiz_score=1.0, retention=None, status="passed")
    s2 = r.start_stage(Stage("Two", "g", ["Tides"]))
    r.add_quiz(s2, [QuizItem("q3", "a3", "f3")])
    assert r.history() == [{"stage": "One", "topics": ["Moon", "Sun"], "score": 1.0}]
    assert r.covered_topics() == ["Moon", "Sun", "Tides"]
    assert {i.question for i in r.retention_sample(s2, 5)} == {"q1", "q2"}
    assert [i.question for i in r.quiz_items(s2)] == ["q3"]
    assert [s["name"] for s in r.stages()] == ["One", "Two"]
    r.close()
