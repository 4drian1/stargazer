"""Local document search with stable citations and source hashes."""
from pathlib import Path
import os
import re

from rules_lab.paths import canonical_sha


def search(query, limit=5):
    if not isinstance(query,str) or not query.strip() or len(query)>1000:
        raise ValueError('请输入检索问题')
    if type(limit) is not int or not 1<=limit<=10:
        raise ValueError('检索数量为1至10')
    roots=[Path(__file__).parent]
    if os.environ.get('STARGAZER_KNOWLEDGE_DIR'):
        roots.append(Path(os.environ['STARGAZER_KNOWLEDGE_DIR']).expanduser().resolve())
    terms=set(re.findall(r'[a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{2}',query.lower()))
    # Chinese bigrams also match terms inside a longer question.
    terms.update(query[i:i+2] for i in range(len(query)-1) if all('\u4e00'<=c<='\u9fff' for c in query[i:i+2]))
    matches=[]
    for root in roots:
        for path in sorted(root.rglob('*.md')):
            if path.stat().st_size>2_000_000:
                continue
            lines=path.read_text('utf8').splitlines()
            for start in range(0,len(lines),12):
                content='\n'.join(lines[start:start+18])
                score=sum(term in content.lower() for term in terms)
                if score:
                    matches.append(dict(score=score,source=str(path.relative_to(root)),line=start+1,
                        text=content,sha=canonical_sha(content),source_kind='project_policy' if root==roots[0] else 'configured_documents'))
    matches.sort(key=lambda m:(-m['score'],m['source'],m['line']))
    return dict(query=query,matches=matches[:limit],method='LOCAL_KEYWORD_BIGRAM',
                note='引用内容按文件保存；原文与项目约定以source_kind区分。')
