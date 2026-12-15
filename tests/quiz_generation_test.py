import asyncio
import copy
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from backend.schemas import ImageAssetPublic, QuizGenerateRequest
from backend.services import quiz_service as quiz
from backend.storage import sqlite

MATERIAL = '模拟信号的幅值连续变化，数字信号的幅值取离散数值。周期信号满足在固定时间间隔后重复。能量信号具有有限的总能量。'


def source():
    return quiz.QuizSource('learn_msg_test', 'assistant', MATERIAL)


def valid_questions():
    topics = [
        ('模拟信号', '以下哪项正确描述模拟信号的幅值特征？', '幅值连续变化', ['仅取两个数值', '只能取整数', '必须保持不变']),
        ('周期信号', '周期信号在时间上具有哪一种特征？', '固定间隔后重复', ['必须单调增加', '幅值必须为零', '只能出现一次']),
        ('能量信号', '能量信号的总能量满足什么条件？', '总能量有限', ['总能量无限', '总能量必须为零', '总能量必须为负']),
    ]
    return [dict(question_type='single', difficulty='easy', knowledge_point=topic,
                 prompt=prompt, choices=[{'id': chr(65+i), 'text': text} for i, text in enumerate([answer, *wrong])],
                 correct_choice_id='A', explanation=f'{topic}的定义给出：{answer}。',
                 source_message_ids=['learn_msg_test'], source_excerpt=MATERIAL)
            for topic, prompt, answer, wrong in topics]


def parse(questions, **kwargs):
    return quiz._questions_from_llm_text(json.dumps({'questions': questions}, ensure_ascii=False),
                                       count=3, sources=[source()], question_types=['single'], **kwargs)


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(sqlite, 'APP_DATA_DIR', tmp_path)
    monkeypatch.setattr(sqlite, 'METADATA_DB_PATH', tmp_path / 'metadata.sqlite3')
    monkeypatch.setattr(quiz, '_resolve_quiz_sources', lambda _: ([source()], '测试', 'conv_test'))
    monkeypatch.setenv('ENABLE_LLM_QUIZ', 'true')


def model(monkeypatch, **kwargs):
    llm = AsyncMock(**kwargs)
    monkeypatch.setitem(sys.modules, 'backend.rag.factory', SimpleNamespace(build_model_functions=lambda: (llm, None)))
    return llm


def test_valid_grounded_questions_preserve_provenance_and_latex():
    raw = valid_questions()
    raw[0]['prompt'] += r'已知 $x(t)=\sin(\omega t)$。'
    parsed = parse(raw, difficulty='easy')
    assert parsed[0].source_excerpt == MATERIAL
    assert r'\omega' in parsed[0].prompt
    assert all(q.source_message_ids == ['learn_msg_test'] for q in parsed)


@pytest.mark.parametrize('failure', ['duplicate', 'near_duplicate', 'missing_quote', 'fake_quote', 'fake_source', 'missing_topic', 'duplicate_choice', 'wrong_type', 'template', 'wrong_difficulty'])
def test_reject_bad_quality(failure):
    raw = valid_questions()
    if failure == 'duplicate': raw[1] = copy.deepcopy(raw[0])
    if failure == 'near_duplicate':
        raw[1] = copy.deepcopy(raw[0]); raw[1]['prompt'] = raw[0]['prompt'].replace('以下哪项', '下列哪项')
    if failure == 'missing_quote': raw[0].pop('source_excerpt')
    if failure == 'fake_quote': raw[0]['source_excerpt'] = '这是来源中不存在的臆造信息和结论。'
    if failure == 'fake_source': raw[0]['source_message_ids'] = ['missing']
    if failure == 'missing_topic': raw[0]['knowledge_point'] = ''
    if failure == 'duplicate_choice': raw[0]['choices'][1]['text'] = raw[0]['choices'][0]['text']
    if failure == 'wrong_type': raw[0]['question_type'] = 'judge'
    if failure == 'template': raw[0]['prompt'] = '根据材料，哪一项最符合应掌握的核心结论？'
    if failure == 'wrong_difficulty': raw[0]['difficulty'] = 'hard'
    with pytest.raises(ValueError): parse(raw, difficulty='easy')


def test_reject_short_batch_and_unescaped_latex():
    with pytest.raises(ValueError, match='3 道'): parse(valid_questions()[:2])
    with pytest.raises(ValueError, match='JSON 格式错误'):
        quiz._questions_from_llm_text('{"questions": [', count=3, sources=[source()], question_types=['single'])


def test_prompt_includes_later_material_and_valid_json_example():
    long_source = quiz.QuizSource('s1', 'assistant', MATERIAL * 20 + '末尾知识点：量化引入误差。')
    assert '末尾知识点：量化引入误差' in quiz._quiz_prompt([long_source], 3)
    from backend.prompts.templates import QUIZ_JSON_FORMAT
    json.loads(QUIZ_JSON_FORMAT[QUIZ_JSON_FORMAT.index('{'):QUIZ_JSON_FORMAT.rindex('}')+1])


def test_invalid_output_has_bounded_retries_and_never_saves_fallback(isolated, monkeypatch, caplog):
    llm = model(monkeypatch, return_value='{"questions": []}')
    with pytest.raises(HTTPException) as error:
        asyncio.run(quiz.generate_quiz(QuizGenerateRequest(count=3)))
    assert error.value.status_code == 502
    assert llm.await_count == 3
    assert 'reason=必须返回 3 道题目' in caplog.text
    with sqlite.metadata_connection() as db:
        assert db.execute('SELECT COUNT(*) FROM quiz_sessions').fetchone()[0] == 0


def test_retry_can_recover_and_persist_grounded_session(isolated, monkeypatch):
    llm = model(monkeypatch, side_effect=['not json', json.dumps({'questions': valid_questions()})])
    session = asyncio.run(quiz.generate_quiz(QuizGenerateRequest(count=3)))
    assert len(session.questions) == 3
    saved = quiz.read_quiz_session(session.id)
    assert saved.questions[0].source_excerpt == MATERIAL
    assert llm.call_args.kwargs['response_format']['type'] == 'json_schema'
    assert 'JSON 格式错误' in llm.call_args.args[0]


def test_model_failure_and_disabled_service_are_explicit(isolated, monkeypatch, caplog):
    llm = model(monkeypatch, side_effect=ConnectionError('test offline'))
    with pytest.raises(HTTPException) as error:
        asyncio.run(quiz.generate_quiz(QuizGenerateRequest()))
    assert error.value.status_code == 503
    assert 'Quiz model call failed' in caplog.text
    monkeypatch.setenv('ENABLE_LLM_QUIZ', 'false')
    with pytest.raises(HTTPException) as error:
        asyncio.run(quiz.generate_quiz(QuizGenerateRequest()))
    assert error.value.status_code == 503
    assert llm.await_count == 1


def test_type_limit_and_historical_templates(isolated):
    with pytest.raises(HTTPException) as error:
        asyncio.run(quiz.generate_quiz(QuizGenerateRequest(count=1, question_types=['single', 'fill'])))
    assert error.value.status_code == 422
    q = parse(valid_questions())[0]
    q.prompt = '复习材料时，应该优先记住哪一点？'
    assert quiz._quiz_question_source_text(q) == ''


def test_image_association_survives_validated_generation():
    questions = parse(valid_questions())
    image = ImageAssetPublic(image_id='image1', document_id='doc1', document_name='测试文档', url='/image1')
    sources = [quiz.QuizSource('learn_msg_test', 'assistant', MATERIAL, related_images=(image,))]
    assert quiz._attach_related_images_to_questions(questions, sources)[0].related_images[0].image_id == 'image1'


def test_evidence_allows_markdown_presentation_but_not_paraphrases():
    assert quiz._evidence_text("**模拟信号**的幅值 `连续变化` [[doc-abc-chunk-001]]。") == "模拟信号的幅值连续变化。"
    assert quiz._evidence_text(r"$x_1$") != quiz._evidence_text(r"$x_2$")


@pytest.mark.parametrize('kind', ['single', 'multi', 'judge', 'fill', 'calc', 'short', 'essay'])
def test_all_supported_types_have_grounded_valid_answers(kind):
    item = valid_questions()[0]
    item['question_type'] = kind
    if kind == 'multi':
        item['correct_choice_ids'] = ['A', 'C']
    if kind == 'judge':
        item['choices'] = [{'id':'A','text':'正确'}, {'id':'B','text':'错误'}]
    if kind == 'fill':
        item['prompt'] = '模拟信号的幅值变化是【1】的。'
        item['standard_answers'] = ['连续']
    if kind in {'calc', 'short', 'essay'}:
        item['reference_answer'] = '模拟信号的幅值连续变化。'
        item['scoring_points'] = ['辨认幅值连续的定义']
    result = quiz._questions_from_llm_text(json.dumps({'questions':[item]}),count=1,
                                         sources=[source()],question_types=[kind])
    assert result[0].question_type == kind


def test_evidence_can_quote_separate_list_items_without_inventing_text():
    source_text = "* **模拟信号**的幅值连续变化，可以取任意值。\n* 周期信号满足在固定时间间隔后重复。"
    raw = valid_questions()
    for q in raw:
        q['source_excerpt'] = "模拟信号的幅值连续变化，可以取任意值。...周期信号满足在固定时间间隔后重复。"
    result = quiz._questions_from_llm_text(json.dumps({'questions':raw}), count=3,
        sources=[quiz.QuizSource('learn_msg_test','assistant',source_text)], question_types=['single'])
    assert len(result) == 3
    raw[0]['source_excerpt'] += "...这是原材料中不存在的伪造知识内容。"
    with pytest.raises(ValueError, match='source_excerpt'):
        quiz._questions_from_llm_text(json.dumps({'questions':raw}), count=3,
            sources=[quiz.QuizSource('learn_msg_test','assistant',source_text)], question_types=['single'])


def test_numeric_choices_keep_signs_and_operators_distinct():
    raw = valid_questions()
    raw[0]['choices'] = [{'id': chr(65+i), 'text': text} for i, text in enumerate(['-1', '1', '0', '2'])]
    assert len(parse(raw)) == 3


def test_evidence_minimum_length_applies_to_the_complete_quote():
    raw = valid_questions()
    for q in raw:
        q['source_excerpt'] = '模拟信号的幅值连续变化...数字信号的幅值取离散数值'
    assert len(parse(raw)) == 3


@pytest.mark.parametrize('location', ['explanation', 'prompt', 'choice'])
def test_option_references_stay_consistent_after_generation(monkeypatch, location):
    question = parse(valid_questions())[0]
    if location == 'choice':
        question.choices[3].text = 'A 和 B 均正确'
    else:
        setattr(question, location, getattr(question, location) + '选项 A 正确，B、C 和 D 错误。')
    monkeypatch.setattr(quiz.random, 'shuffle', lambda items: items.reverse())
    result = quiz._randomize_choices(question)
    assert result.choices == question.choices
    assert result.correct_choice_id == 'A'
    assert result.explanation == question.explanation


def test_independent_choices_shuffle_with_matching_answer(monkeypatch):
    question = parse(valid_questions())[0]
    monkeypatch.setattr(quiz.random, 'shuffle', lambda items: items.reverse())
    result = quiz._randomize_choices(question)
    assert result.correct_choice_id == 'D'
    assert result.choices[-1].text == question.choices[0].text


def test_evidence_ids_copy_original_formula_without_model_transcription():
    sources = [quiz.QuizSource('s1', 'assistant', r'角频率与频率的关系为 $\omega = 2\pi f$。')]
    raw = valid_questions()[0]
    raw.update(source_message_ids=['s1'], source_evidence_ids=['E1'], source_excerpt='模型错误改写的内容')
    raw['explanation'] = '材料 [E1] 给出角频率与频率的关系。'
    question = quiz._questions_from_llm_text(json.dumps({'questions':[raw]}), count=1,
        sources=sources, question_types=['single'])[0]
    assert question.source_excerpt == sources[0].content
    assert question.explanation == '材料 给出角频率与频率的关系。'
    assert '[E1]' in quiz._quiz_prompt(sources, 1)


@pytest.mark.parametrize('ids', [['E999'], [], ['E1'] * 5, [None]])
def test_reject_invalid_evidence_ids(ids):
    raw = valid_questions()
    raw[0]['source_evidence_ids'] = ids
    with pytest.raises(ValueError, match='依据编号'): parse(raw)


def test_evidence_ids_authoritatively_bind_sources():
    raw = valid_questions()[0]
    raw['source_evidence_ids'] = ['E2']
    sources = [source(), quiz.QuizSource('other', 'assistant', '另一份材料介绍了模拟信号幅值连续变化。')]
    result = quiz._questions_from_llm_text(json.dumps({'questions':[raw]}), count=1,
        sources=sources, question_types=['single'])[0]
    assert result.source_message_ids == ['other']
    assert result.source_excerpt == sources[1].content


def test_reject_json_escaped_control_characters_in_formulas():
    raw = valid_questions()
    raw[0]['explanation'] = '非法控制字符\x01不应被接受。'
    with pytest.raises(ValueError, match='控制字符'): parse(raw)


@pytest.mark.parametrize('command', ['times', 'text', 'theta', 'frac', 'begin', 'beta', 'right', 'nu', 'omega', 'underbrace', 'tanh'])
def test_repair_unescaped_latex_without_corrupting_valid_json(command):
    original = {'formula': '$\\' + command + '{x}$'}
    correct = json.dumps(original)
    broken = correct.replace('\\\\' + command, '\\' + command)
    assert quiz._decode_quiz_json(broken) == original
    assert quiz._decode_quiz_json(correct) == original


def test_preserve_json_newlines_quotes_and_backslashes():
    original = {'text': 'line\nnext\tcolumn "quoted"', 'formula': r'$a \\ b$'}
    assert quiz._decode_quiz_json(json.dumps(original)) == original


def test_only_failed_questions_are_regenerated(isolated, monkeypatch):
    raw = valid_questions()
    broken = copy.deepcopy(raw)
    broken[1]['source_excerpt'] = '这不是真实材料中的引用，必须拒绝。'
    llm = model(monkeypatch, side_effect=[json.dumps({'questions': broken}), json.dumps({'questions': [raw[1]]})])
    result = asyncio.run(quiz.generate_quiz(QuizGenerateRequest(count=3)))
    assert len(result.questions) == 3
    assert llm.await_count == 2
    assert '生成 1 道' in llm.call_args.args[0]
    assert raw[0]['prompt'] in llm.call_args.args[0]
    assert {q.prompt for q in result.questions} == {q['prompt'] for q in raw}


def test_schema_constrains_types_and_valid_evidence():
    schema = quiz._quiz_response_format(['single','multi','judge','fill','calc'], ['E1','E2'], 5)['json_schema']['schema']
    import jsonschema
    questions = valid_questions()[:1]
    questions[0]['source_evidence_ids'] = ['E1']
    fields = schema['properties']['questions']['items']['anyOf'][0]['properties']
    single = {k:v for k,v in questions[0].items() if k in fields}
    schema['properties']['questions']['minItems'] = 1
    schema['properties']['questions']['maxItems'] = 1
    jsonschema.validate({'questions':[single]}, schema)
    single['source_evidence_ids'] = ['E999']
    with pytest.raises(jsonschema.ValidationError): jsonschema.validate({'questions':[single]}, schema)


def test_missing_types_are_retried_without_replacing_valid_questions(isolated, monkeypatch):
    raw = valid_questions()
    judge = {**raw[1], 'question_type':'judge', 'correct_choice_id':'A'}
    fill = {**raw[2], 'question_type':'fill', 'prompt':'能量信号的总能量是【1】的。', 'standard_answers':['有限']}
    llm = model(monkeypatch, side_effect=[json.dumps({'questions':raw}), json.dumps({'questions':[judge,fill]})])
    result = asyncio.run(quiz.generate_quiz(QuizGenerateRequest(count=3, question_types=['single','judge','fill'])))
    assert [q.question_type for q in result.questions] == ['single','judge','fill']
    assert result.questions[0].prompt == raw[0]['prompt']
    assert '生成 2 道' in llm.call_args.args[0]



def test_hide_unbracketed_evidence_labels_from_display():
    raw = valid_questions()
    raw[0]['explanation'] = '材料E1给出定义，依据 E1 可以判断。'
    assert parse(raw)[0].explanation == '材料给出定义，依据 可以判断。'
