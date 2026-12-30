"""Portable, read-only retrieval of complete style prompts. Python standard library only.

build indexes originals (it does not copy them); get returns their full verified text.
list shows the catalog page by page (brief lines by default) for choosing candidates.
Search is lexical candidate retrieval, never an aesthetic or semantic verdict: it scores
name matches above 长什么样/适合/关键词 metadata above body text, degrades a long CJK query
to bigrams when nothing matches, and spreads hits across categories so one folder cannot
fill the whole page.

Library root resolution: --root, then env FY_STYLE_LIBRARY_ROOT, then "root"/"roots" in
adapters/style-library.config.json (relative paths are resolved against the skill root;
多个候选时取第一个真的存在 风格提示词/ 的那条，因为这份 config 会跨机器同步）。
The library is never written: build writes only the index under the skill root.
Index defaults to adapters/style-index.json under the skill root.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path, PureWindowsPath

if hasattr(sys.stdout, 'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
ID = re.compile(r'^([A-Z]+\d+)(?:[_\s]|$)', re.I)
SKILL_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INDEX = SKILL_ROOT/'adapters'/'style-index.json'
CONFIG_FILE = SKILL_ROOT/'adapters'/'style-library.config.json'
META_KEYS = {'分类':'category_label','长什么样':'look','适合':'fit','关键词':'keywords',
             '风格':'style','年份':'year'}
# Query words are separated by any of these, so "温暖 卡通" and "温暖、卡通" behave the same.
SPLIT = re.compile(r'[\s,，、;；/|()（）\-–—]+')
WEIGHTS = {'name':8,'meta':4,'body':1}


def config_root_candidates(cfg):
    """config 里可以写 root（字符串或数组）和 roots（数组），按顺序当成候选。"""
    raw = []
    root = cfg.get('root')
    if isinstance(root, str) and root.strip(): raw.append(root)
    elif isinstance(root, list): raw.extend([v for v in root if isinstance(v, str) and v.strip()])
    for v in cfg.get('roots') or []:
        if isinstance(v, str) and v.strip(): raw.append(v)
    out = []
    for i, r in enumerate(raw, 1):
        p = Path(r)
        if not p.is_absolute(): p = SKILL_ROOT/p
        out.append((str(p), 'config:%s#%d' % (CONFIG_FILE.name, i)))
    return out

def resolve_root(cli_root):
    """--root > FY_STYLE_LIBRARY_ROOT > config 候选列表里第一个真实存在的库。

    config 由客户端在两台机器之间同步，写死某一台机器的绝对路径会顶坏另一台；
    所以 config 里可以列多个候选（本机仓库路径、云电脑路径、技能旁的相对路径），
    各机自动命中自己那一条。
    """
    if cli_root: return cli_root, 'cli'
    env = os.environ.get('FY_STYLE_LIBRARY_ROOT')
    if env: return env, 'env:FY_STYLE_LIBRARY_ROOT'
    candidates = []
    if CONFIG_FILE.is_file():
        try:
            candidates = config_root_candidates(json.loads(CONFIG_FILE.read_text(encoding='utf-8-sig')))
        except Exception:
            candidates = []
    for path, source in candidates:
        if (Path(path)/'风格提示词').is_dir(): return path, source
    if candidates: return candidates[0]
    raise ValueError('MISSING_LIBRARY_ROOT: pass --root, set FY_STYLE_LIBRARY_ROOT, or set "root"/"roots" in '+str(CONFIG_FILE))

def category_of(row):
    parts = row['path'].split('/')
    return parts[1] if row['kind']=='prompt' and len(parts)>2 else '示例'

def metadata(text):
    out = {}
    for line in text.splitlines()[:20]:
        m = re.match(r'^\s*-\s*([^：:]+)[：:]\s*(.+)$', line)
        if m and m[1].strip() in META_KEYS: out[META_KEYS[m[1].strip()]] = m[2].strip()
    return out

def digest(raw): return hashlib.sha256(raw).hexdigest()

def index_library(root):
    root=Path(root).resolve()
    prompt_root=root/'风格提示词'
    if not prompt_root.is_dir(): raise ValueError('MISSING_PROMPT_DIRECTORY: '+str(prompt_root))
    rows=[]
    sources=[('prompt',prompt_root.rglob('*.md')),('example',(root/'示例').rglob('提示词.md'))]
    for kind,paths in sources:
        for path in sorted(paths):
            label=path.stem if kind=='prompt' else path.parent.name
            match=ID.match(label)
            if not match: raise ValueError('UNRECOGNIZED_STYLE_ID: '+str(path))
            raw=path.read_bytes(); text=raw.decode('utf-8-sig')
            rows.append({'id':match[1].upper(),'name':label[match.end():], 'kind':kind,
                         'path':path.relative_to(root).as_posix(),'sha256':digest(raw),
                         'bytes':len(raw),'lines':len(text.splitlines())})
    ids=[r['id'] for r in rows if r['kind']=='prompt']
    if len(set(ids))!=len(ids): raise ValueError('DUPLICATE_FORMAL_ID')
    version=digest('\n'.join(r['path']+'\t'+r['sha256'] for r in rows).encode('utf-8'))
    return {'schema_version':1,'library_version':version,'prompt_count':len(ids),'entries':rows,
            'content_included':False,'search_is_semantic_judgment':False}

def safe_file(root, rel):
    p=(Path(root).resolve()/rel).resolve()
    if not p.is_relative_to(Path(root).resolve()): raise ValueError('PATH_OUTSIDE_LIBRARY')
    if not p.is_file(): raise FileNotFoundError('MISSING_STYLE_FILE: '+str(p))
    return p

def read_row(root,row):
    p=safe_file(root,row['path']); raw=p.read_bytes()
    if digest(raw)!=row['sha256']: raise ValueError('STYLE_VERSION_CHANGED: '+row['path'])
    return raw.decode('utf-8-sig')

def select(index, query, kind=None):
    rows=[r for r in index['entries'] if kind is None or r['kind']==kind]
    exact=[r for r in rows if r['id']==query.upper() or r['path']==query or r['name']==query]
    if not exact: exact=[r for r in rows if query.casefold() in r['name'].casefold()]
    if not exact: raise ValueError('STYLE_NOT_FOUND: '+query)
    if len(exact)!=1:
        raise ValueError('AMBIGUOUS_STYLE: '+json.dumps([{k:r[k] for k in ['id','kind','path']} for r in exact],ensure_ascii=False))
    return exact[0]

def dependency_candidates(root,row,text):
    # Deliberately conservative hints. Paths in prose / dynamic imports need human review.
    found=re.findall(r'`([^`\n]+\.(?:html|md|json|js|ts|tsx|woff2?|ttf|otf|svg|png|jpg|mp[34]|wav))`',text)
    out=[]
    for token in dict.fromkeys(found):
        absolute=PureWindowsPath(token).is_absolute() or Path(token).is_absolute()
        if token.startswith(('http:','https:')):
            out.append({'reference':token,'status':'external_not_requested'}); continue
        p=Path(token) if absolute else Path(root)/Path(row['path']).parent/token
        out.append({'reference':token,'status':'exists' if p.is_file() else 'not_found_at_literal_path',
                    'absolute_dependency':absolute,'candidate_path':str(p)})
    return out

# ---------- ordering, scoring, paging ----------

def natural_key(row):
    """O1, O2, O10 ... instead of O1, O10, O2."""
    m=re.match(r'^([A-Z]+)(\d+)$',row['id'])
    return (category_of(row), m.group(1), int(m.group(2)) if m else 0, row['name'])

def bigrams(text):
    """Chinese queries arrive unsegmented: fall back to overlapping 2-char grams."""
    chars=[c for c in text if not re.match(r'[\s\W_]',c)]
    return list(dict.fromkeys(''.join(chars[i:i+2]) for i in range(len(chars)-1)))

def score_row(terms, row, text, meta):
    """Name beats catalog metadata beats body; each term counts once."""
    name=(row['id']+' '+row['name']).casefold()
    meta_f=(' '.join(meta.values())+' '+category_of(row)).casefold()
    body=text.casefold()
    total=0; where={'name':[],'meta':[],'body':[]}
    for term in terms:
        if term in name: total+=WEIGHTS['name']; where['name'].append(term)
        elif term in meta_f: total+=WEIGHTS['meta']; where['meta'].append(term)
        elif term in body: total+=WEIGHTS['body']; where['body'].append(term)
    return total, where

def diversify(hits, per_category):
    """Spread results: one folder cannot own the page."""
    out=[]; seen={}
    for h in hits:
        cat=h['category']
        if per_category and seen.get(cat,0)>=per_category: continue
        seen[cat]=seen.get(cat,0)+1; out.append(h)
    return out

def search(root,index,query,category=None,limit=10,per_category=3):
    terms=[w for w in SPLIT.split(query.strip()) if w]
    if not terms: raise ValueError('EMPTY_QUERY')
    rows=[r for r in index['entries'] if not category or category.casefold() in category_of(r).casefold()]
    def run(ts):
        hits=[]
        for r in rows:
            text=read_row(root,r); meta=metadata(text)
            s,where=score_row([t.casefold() for t in ts],r,text,meta)
            if s:
                # 同分时优先元信息更完整的条目（能读到更多可判断的内容），这不是审美判断
                richness=len(meta.get('look',''))+len(meta.get('fit',''))+len(meta.get('keywords',''))
                hits.append({**r,'category':category_of(r),'score':s,'matched':where,
                             'look':meta.get('look',''),'_richness':richness})
        return hits
    hits=run(terms); mode='words'
    if not hits and len(terms)==1 and len(query.strip())>=4 and not re.search(r'[A-Za-z0-9]',query):
        terms=bigrams(query); hits=run(terms); mode='bigrams'
    hits.sort(key=lambda h:(-h['score'],-h.get('_richness',0),natural_key(h)))
    total=len(hits)
    kept=diversify(hits,per_category)[:limit]
    return {'query':query,'mode':mode,'terms':terms,'total_hits':total,
            'category_filter':category,'per_category':per_category,'hits':kept}

def catalog(root,index,category=None,kind=None,offset=0,limit=0):
    rows=[]
    for r in index['entries']:
        if kind and r['kind']!=kind: continue
        cat=category_of(r)
        if category and category.casefold() not in cat.casefold(): continue
        rows.append({'id':r['id'],'name':r['name'],'kind':r['kind'],'category':cat,'path':r['path'],
                     **metadata(read_row(root,r))})
    rows.sort(key=lambda r:(r['category'],natural_key(r)[1],natural_key(r)[2],r['name']))
    total=len(rows)
    window=rows[offset:offset+limit] if limit else rows[offset:]
    return window,total

def category_counts(index):
    counts={}
    for r in index['entries']:
        if r['kind']!='prompt': continue
        c=category_of(r); counts[c]=counts.get(c,0)+1
    return counts

# ---------- text rendering ----------

def clip(text,n=90):
    text=(text or '').replace('\n',' ').strip()
    return text if len(text)<=n else text[:n]+'…'

def brief_row(r):
    bits=[r['id'],r['name'] or '（未命名）',f"[{r['category']}]"]
    if r.get('look'): bits.append('长相：'+clip(r['look'],70))
    if r.get('fit'): bits.append('适合：'+clip(r['fit'],34))
    if r.get('keywords'): bits.append('关键词：'+clip(r['keywords'],30))
    return '  '.join(bits)

def brief_hit(h):
    where='/'.join(k for k in ('name','meta','body') if h['matched'][k]) or '-'
    return (f"{h['id']}  {h['name'] or '（未命名）'}  [{h['category']}]  score={h['score']}  "
            f"命中={where}  长相：{clip(h.get('look',''),70)}")

def selection_queries(content,names):
    queries=list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9])([A-Za-z]+\d+)(?![A-Za-z0-9])',content)))
    if names:
        for line in content.splitlines():
            line=line.strip().lstrip('-*0123456789.、) ').strip()
            if line and not line.startswith('#') and not re.search(r'(?<![A-Za-z0-9])[A-Za-z]+\d+(?![A-Za-z0-9])',line):
                queries.append(line)
    return list(dict.fromkeys(queries))

def main():
    ap = argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command',choices=['build','list','search','get','selection'])
    ap.add_argument('--root',help='Library root containing 风格提示词 and optional 示例 (see resolution order above)')
    ap.add_argument('--index',default=str(DEFAULT_INDEX))
    ap.add_argument('--query',default='')
    ap.add_argument('--kind',choices=['prompt','example'])
    ap.add_argument('--category',help='list/search: substring of the category folder, e.g. L_ or 卡通')
    ap.add_argument('--limit',type=int,default=None,
                    help='list 默认 40（0=全部）；search 默认 10')
    ap.add_argument('--offset',type=int,default=0,help='list: 从第几条开始，用于翻页')
    ap.add_argument('--per-category',type=int,default=3,dest='per_category',
                    help='search: 每个分类最多几条，默认 3，0=不限')
    ap.add_argument('--format',choices=['brief','json'],default='brief',
                    help='list/search 输出：brief（逐条一行，省 token，默认）或 json')
    ap.add_argument('--selection-file')
    ap.add_argument('--names',action='store_true',help='selection: also treat lines without an ID as exact/contained names')
    ap.add_argument('--audit-dependencies',action='store_true')
    a=ap.parse_args()
    try:
        a.root,root_source=resolve_root(a.root)
        if not Path(a.root).is_dir(): raise ValueError('LIBRARY_ROOT_NOT_FOUND ('+root_source+'): '+a.root)
        if a.command=='build':
            result=index_library(a.root)
            Path(a.index).parent.mkdir(parents=True,exist_ok=True)
            Path(a.index).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            print(json.dumps({k:result[k] for k in ['library_version','prompt_count','content_included']},ensure_ascii=False)); return
        index=json.loads(Path(a.index).read_text(encoding='utf-8-sig'))
        if a.command=='list':
            limit=40 if a.limit is None else max(0,a.limit)
            rows,total=catalog(a.root,index,a.category,a.kind,a.offset,limit)
            end=a.offset+len(rows)
            if a.format=='json':
                print(json.dumps(rows,ensure_ascii=False,indent=2))
            else:
                for r in rows: print(brief_row(r))
            more='；下一批：--offset '+str(end) if end<total else ''
            print(f'[list] {a.offset+1 if rows else 0}–{end} / {total} 条，每分类共 '
                  f'{json.dumps(category_counts(index),ensure_ascii=False)}{more}')
            return
        if a.command=='search':
            limit=10 if a.limit is None else max(1,a.limit)
            res=search(a.root,index,a.query,a.category,limit,a.per_category)
            if a.format=='json':
                for h in res['hits']: h.pop('_richness',None)
                print(json.dumps(res,ensure_ascii=False,indent=2)); return
            if not res['hits']:
                print('未命中。检索是词面匹配，不是语义判断：换更具体的材质/年代/物件词，'
                      '或先 list --category 浏览分类。')
            for h in res['hits']:
                print(brief_hit(h))
            print(f"[search] 模式={res['mode']} 词={res['terms']} 共命中 {res['total_hits']} 条，"
                  f"每分类≤{a.per_category} 条铺开显示 {len(res['hits'])} 条；"
                  f"命中只是候选，选定前用 get 读全文")
            return
        if a.command=='selection':
            if not a.selection_file: raise ValueError('MISSING_SELECTION_FILE')
            content=Path(a.selection_file).read_text(encoding='utf-8-sig')
            queries=selection_queries(content,a.names)
            if not queries: raise ValueError('NO_STYLE_IDS_IN_SELECTION')
            # Resolve ALL selections before emitting any partial success.
            selected=[select(index,q,a.kind) for q in queries]
        else: selected=[select(index,a.query,a.kind)]
        results=[]
        for row in selected:
            content=read_row(a.root,row)
            result={**row,'library_version':index['library_version'],'content':content}
            if a.audit_dependencies:
                result['dependency_candidates']=dependency_candidates(a.root,row,content)
                result['dependency_audit_complete']=False
            results.append(result)
        print(json.dumps(results,ensure_ascii=False,indent=2))
    except (ValueError,OSError,KeyError,json.JSONDecodeError) as e:
        print(str(e),file=sys.stderr); raise SystemExit(2)

if __name__=='__main__': main()
