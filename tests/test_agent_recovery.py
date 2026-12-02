import json

from core.security import public_agent_route as route
from intelligence import agent
from tests import test_agent as owner

home=owner.home
TODAY=owner.TODAY

def test_source_only_change_is_preserved(home):
    path=home/'inv.jsonl'
    view={'a':{'url':'https://example.org/first'},'b':{'url':'https://example.org/second'}}
    item={'question':'Can the route recover?','findings':'Not established.','next_step':'Verify.','refs':['a']}
    agent.keep_investigations([item],view,TODAY,path)
    agent.keep_investigations([{**item,'refs':['a','b']}],view,TODAY,path)
    rows=[json.loads(x) for x in path.read_text().splitlines()]
    assert 'https://example.org/second' in rows[-1]['sources'],rows

def test_duplicate_questions_in_one_reply_keep_one_identity(home):
    path=home/'inv.jsonl'
    agent.keep_investigations([{'question':'Can supply recover?','findings':'First'}, {'question':'can supply recover','findings':'Updated'}],{},TODAY,path)
    rows=route.investigations(path)
    assert len(rows)==1,rows

def test_replay_keeps_identity_outside_prompt_window(home):
    path=home/'inv.jsonl'
    for i in range(13):
        agent.keep_investigations([{'question':f'Question {i}?','findings':'Original'}],{},TODAY,path)
    before=[json.loads(x) for x in path.read_text().splitlines()]
    first=before[0]['id']
    agent.keep_investigations([{'id':first,'question':'Question 0?','findings':'Updated'}],{},TODAY,path)
    after=[json.loads(x) for x in path.read_text().splitlines()]
    assert after[-1]['id']==first,after[-1]
