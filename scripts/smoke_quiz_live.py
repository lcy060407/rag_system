"""Exercise the real quiz API/model with an isolated database and existing study material.

Example (on the model host):
  .venv/bin/python scripts/smoke_quiz_live.py --conversation-id ID --count 5 --types single
Only GET requests read the source server; generated sessions and attempts live in a temporary DB.
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--conversation-id', required=True)
    parser.add_argument('--source-api', default='http://127.0.0.1:8000')
    parser.add_argument('--env-file', default='.env')
    parser.add_argument('--count', type=int, default=5)
    parser.add_argument('--types', nargs='+', default=['single'])
    parser.add_argument('--output', default='/tmp/quiz-live-result.json')
    args = parser.parse_args()
    from dotenv import load_dotenv
    load_dotenv(args.env_file)
    from backend.config import load_runtime_config
    load_runtime_config()
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.quizzes import router
    from backend.schemas import ConversationCreate, ImageAssetPublic
    from backend.services.conversation_service import create_conversation, append_message
    from backend.services.quiz_service import read_quiz_session
    from backend.storage import sqlite

    # Keep raw model outputs only in the explicit local test artifact for diagnosis.
    from backend.rag import factory
    build_functions = factory.build_model_functions
    raw_outputs = []
    def observed_functions(*positional, **kwargs):
        llm, vision = build_functions(*positional, **kwargs)
        async def observed_llm(*args_, **kwargs_):
            raw = await llm(*args_, **kwargs_)
            raw_outputs.append(raw)
            Path(args.output + '.raw.json').write_text(json.dumps(raw_outputs, ensure_ascii=False, indent=2))
            return raw
        return observed_llm, vision
    factory.build_model_functions = observed_functions
    with urlopen(f'{args.source_api}/api/conversations/{args.conversation_id}/messages') as response:
        messages = json.load(response)
    messages = [m for m in messages if m['role'] == 'assistant' and m['status'] == 'sent']
    assert messages, 'No completed learning answers'
    with tempfile.TemporaryDirectory(prefix='quiz-live-') as directory:
        sqlite.APP_DATA_DIR = Path(directory)
        sqlite.METADATA_DB_PATH = Path(directory) / 'metadata.sqlite3'
        conversation = create_conversation(ConversationCreate(id='quiz_live_validation', title='出题隔离验收'))
        for m in messages:
            append_message(conversation_id=conversation.id, role='assistant', content=m['content'],
                           document_ids=m['document_ids'], message_id=m['id'],
                           related_images=[ImageAssetPublic(**i) for i in m.get('related_images', [])])
        app = FastAPI()
        app.include_router(router)
        with TestClient(app) as client:
            start = time.monotonic()
            response = client.post('/api/quizzes/generate', json={'conversation_id': conversation.id,
                'count': args.count, 'question_types': args.types, 'difficulty': 'mixed'})
            data = response.json()
            report = {'status_code': response.status_code, 'seconds': round(time.monotonic()-start, 1),
                      'requested_count': args.count, 'requested_types': args.types, 'response': data}
            Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2))
            assert response.status_code == 200, data
            questions = data['questions']
            assert len(questions) == args.count
            assert set(q['question_type'] for q in questions) == set(args.types)
            assert len({q['prompt'] for q in questions}) == args.count
            assert all(q['source_excerpt'] and q['source_message_ids'] and q['knowledge_point'] for q in questions)
            assert read_quiz_session(data['id']).questions[0].source_excerpt
            objective = {'single', 'multi', 'judge', 'fill'}
            if set(args.types) <= objective:
                answers = []
                for q in questions:
                    answers.append({'question_id':q['id'], 'selected_choice_id':q['correct_choice_id'],
                        'selected_choice_ids':q['correct_choice_ids'],
                        'text_answer':';'.join(a.split('|')[0] for a in q['standard_answers'])})
                first = questions[0]
                if first['question_type'] in {'single','judge'}:
                    answers[0]['selected_choice_id'] = next(c['id'] for c in first['choices'] if c['id'] != first['correct_choice_id'])
                    result = client.post(f"/api/quizzes/{data['id']}/submit", json={'answers':answers})
                    assert result.status_code == 200, result.text
                    assert result.json()['correct_count'] == args.count-1
                    wrong = client.get('/api/wrong-questions').json()
                    assert len(wrong) == 1
                    report['grading'] = {'correct':args.count-1, 'total':args.count, 'wrong_book_count':len(wrong)}
            report['passed'] = True
            Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({k:v for k,v in report.items() if k!='response'},ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
