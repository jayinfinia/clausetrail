"""Bounded retrieval with original offsets and deterministic ranking.

Three steps: index (split each document into passage windows and count terms, cached by content), score
(BM25-style lexical score, optionally fused with a local embedding model, see embeddings.py) and select
(fill the context budget fairly across documents)."""
import hashlib
import math
import re
import threading
from array import array
from collections import Counter, OrderedDict

from backend.services import embeddings

STOP={'the','and','for','what','which','does','can','are','how','that','this','with','from','about','please','tell','under','have','has','our','their','agreement','agreements'}
SYNONYMS=[{'redistribute','redistribution','transfer','share','sharing','third','parties'}, {'confidential','confidentiality','disclose','disclosure','secret'}, {'end','expiration','expire','expiry','term','termination'}, {'return','destroy','destruction','dispose','disposal'}, {'consent','approval','permission','permitted'}, {'renew','renewal','extend','extension'}, {'use','uses','purpose','permitted','evaluation','research'}, {'restrictions','restriction','obligations','obligation','recipient','must','prohibited','confidentiality','renewal','permitted'}]

def stem(word):
    """Light, consistent suffix stripping so 'expires', 'expired', 'expiring' and 'expire' all become 'expir'.
    Applied to questions and passages alike; conservative with short words and numbers."""
    if len(word)<=4 or word.isdigit() or word.endswith(('ss','us','is')):return word
    for suffix,keep in (('ies','y'),('ing',''),('ed',''),('es',''),('s','')):
        if word.endswith(suffix) and len(word)-len(suffix)>=4:
            word=word[:-len(suffix)]+keep;break
    return word[:-1] if word.endswith('e') and len(word)>4 else word

def terms(text):
    return [stem(word) for word in re.findall(r'[a-z0-9]{2,}',text.casefold()) if word not in STOP]

SYNONYMS=[{stem(w) for w in group} for group in SYNONYMS]

WINDOW,STRIDE=600,450  # characters; small windows rank better, and adjacent ones are merged before they are sent
CACHE_DOCUMENTS=1000  # beyond this every question rebuilds indexes, which takes seconds

OPENING=6000  # characters searched for the parties, which sit after any cover page and table of contents
_SUFFIX=r'(?:Inc(?:orporated)?|INC(?:ORPORATED)?|Corp(?:oration)?|CORP(?:ORATION)?|Company|COMPANY|Co|CO|LLC|L\.L\.C|Ltd|LTD|Limited|LIMITED|LP|L\.P|LLP|L\.L\.P|PLC|plc|N\.V|NV|B\.V|BV|GmbH|GMBH|AG|S\.A|SA|N\.A|Pty|PTY)'
_PARTY=re.compile(r"((?:[a-z]?[A-Z0-9][\w&'’.\-]*,?\s+)(?:(?:[a-z]?[A-Z0-9][\w&'’.\-]*|of|and|the|de|&),?\s+){0,6}?)\(?"+_SUFFIX+r'\b')
_NOT_PARTY={'the','a','an','this','agreement','between','among','and','by','of','exhibit','dated','inc','corp','corporation','llc','ltd','limited','co','company','lp','llp','plc','with','to'}
_ROLES={'first','second','third','new','licensor','licensee','sublicensee','merger','amendment','amended','restated','renewal','exclusivity','exclusive','termination','party','parties','affiliate','affiliates','customer','customers'}

def words(text):
    return re.findall(r'[a-z0-9]+',text.casefold())

def party_names(blocks):
    """Company names in a document's opening, as word tuples without the legal suffix: 'Antares Pharma, Inc.' gives
    ('antares','pharma'). Used only to see which agreement a question is about, never shown as a fact."""
    text='';found=set()
    for block in blocks:
        text+=str(block['text'])+' '
        if len(text)>=OPENING:break
    for m in _PARTY.finditer(re.sub(r'\s+',' ',text[:OPENING])):
        name=words(m.group(1))
        while name and name[0] in _NOT_PARTY:name=name[1:]
        while name and name[-1] in _NOT_PARTY:name=name[:-1]
        if name and len(''.join(name))>=3:found.add(tuple(name))
    return found

class DocumentIndex:
    """Passage windows and term statistics of one document. Holds text and counts only, never review state."""
    __slots__=('fingerprint','passages','lengths','postings','terms','parties')
    def __init__(self,fingerprint,blocks):
        self.fingerprint=fingerprint; self.passages=[]; self.lengths=[]; self.postings={}
        for block in blocks:
            text=block['text']
            for start in range(0,len(text),STRIDE):
                passage=text[start:start+WINDOW]
                if not passage.strip():continue
                tokens=Counter(terms(passage)); i=len(self.passages)
                self.passages.append((str(block['id']),block['locator'],passage,start)); self.lengths.append(sum(tokens.values()))
                for word,count in tokens.items():self.postings.setdefault(word,array('I')).extend((i,count))  # window, count, window, ...
        self.terms=set(self.postings); self.parties=party_names(blocks)

_cache=OrderedDict(); _lock=threading.Lock()

def fingerprint(blocks):
    """Content hash of a document's blocks: any change to text, order or locators gives a new index."""
    parts=[]
    for b in blocks:
        for part in (str(b['id']),str(b['locator']),b['text']):
            raw=part.encode('utf-8','surrogatepass'); parts.append(len(raw).to_bytes(8,'little')); parts.append(raw)
    return hashlib.blake2b(b''.join(parts),digest_size=16).hexdigest()  # one call: hashing piece by piece is far slower

def document_index(record):
    """The cached index of a record the caller is already authorized to read. The key is the content itself,
    so a stale or another document's index cannot be returned; the least recently used are dropped."""
    blocks=record.blocks or []; key=fingerprint(blocks)
    with _lock:
        found=_cache.get(key)
        if found is not None:_cache.move_to_end(key);return found
    built=DocumentIndex(key,blocks)
    with _lock:
        _cache[key]=built
        while len(_cache)>CACHE_DOCUMENTS:_cache.popitem(last=False)
    return built

def forget(record):
    """Drop a deleted document's text and vectors from memory and disk."""
    key=fingerprint(record.blocks or [])
    with _lock:_cache.pop(key,None)
    embeddings.forget(key)

def warm(record):
    """Prepare a newly imported document so that its first question does not pay for indexing."""
    index=document_index(record)
    if embeddings.enabled():embeddings.document_vectors(index)

def clear_cache():
    with _lock:_cache.clear()

def expand(question_terms):
    expanded=set(question_terms)
    for group in SYNONYMS:
        if question_terms & group:expanded.update(group)
    return sorted(expanded)  # sorted: float sums, and so ties, do not depend on hash order

def lexical_scores(question_terms,indexes):
    """One list of BM25-style scores per document, with term statistics over the documents in scope."""
    total=sum(len(ix.passages) for ix in indexes); avg=sum(sum(ix.lengths) for ix in indexes)/max(1,total) or 1
    scores=[[0.0]*len(ix.passages) for ix in indexes]
    for word in expand(question_terms):
        hits=[(n,ix.postings[word]) for n,ix in enumerate(indexes) if word in ix.postings]
        if not hits:continue
        df=sum(len(p) for _,p in hits)//2; weight=math.log(1+(total-df+.5)/(df+.5))*2.2*(1 if word in question_terms else .45)
        for n,postings in hits:
            lengths=indexes[n].lengths; row=scores[n]
            for i,tf in zip(postings[::2],postings[1::2]):row[i]+=weight*tf/(tf+1.2*(.25+.75*lengths[i]/avg))
    return scores

RRF_K=5             # reciprocal rank fusion constant, chosen on CUAD dev
FEW_DOCUMENTS=5     # up to this many matched documents each get a reserved opening and a wide share
EXPAND=(1,)         # also take the window after a match: small windows alone clip long clauses
NAMED_SHARE=.85     # of the budget, for agreements the question names, when others are in scope too
SURVEY_MATCHES=3    # passages per agreement when every agreement is checked
MAX_PASSAGE=1800    # merged passages stay short enough to check at a glance and to quote in full

def best_first(scores):
    """Positions from highest to lowest score; equal scores keep their order."""
    return sorted(range(len(scores)),key=scores.__getitem__,reverse=True)

def fuse(lexical,dense):
    """Reciprocal rank fusion: only the two rankings are combined, so their score scales never need calibrating."""
    total=[0.0]*len(lexical)
    for scores in (lexical,dense):
        for rank,i in enumerate(best_first(scores)):
            if scores is lexical and not scores[i]:break  # no shared word is no evidence, whatever the position
            total[i]+=1/(RRF_K+rank)
    return total

def fill(picked,rounds,indexes,limit,per_doc_limit,lead_chars,expand_by):
    """Add the ranked windows of some documents ({document: windows, best first}) until limit or budget is reached."""
    few=len(rounds)<=FEW_DOCUMENTS; count=Counter()
    share=per_doc_limit or (limit//max(1,len(rounds)) if few else max(3,40//len(rounds)))
    def opening(n):
        used=0
        for i,(_,_,text,_) in enumerate(indexes[n].passages):
            if used>=lead_chars:return
            yield i
            used+=len(text)
    if few:
        for n in rounds:
            for i in opening(n):
                if len(picked)<limit:picked.add(n,i)
    # Round-robin by rank so repeated clauses across many agreements do not crowd out other documents.
    for level in range(share):
        for items in rounds.values():
            if level<len(items) and len(picked)<limit and picked.add(*items[level]):
                n,i=items[level]; count[n]+=1; block=indexes[n].passages[i][0]
                for j in expand_by:  # complete the clause around the match, within its own block
                    if 0<=i+j<len(indexes[n].passages) and indexes[n].passages[i+j][0]==block and len(picked)<limit:picked.add(n,i+j)
    if not few:
        for n in list(count):
            for i in opening(n):
                if count[n]<share and picked.add(n,i):count[n]+=1

def evidence(records,picked):
    """The chosen passages with the source identity that answers cite and recheck."""
    out=[]
    for n,block_id,locator,start,text in picked.passages():
        r=records[n]
        out.append({'agreement_id':r.id,'filename':r.filename,'block_id':block_id,'locator':locator,'text':text,'start':start,'end':start+len(text),'version':r.source_version,'digest':r.digest,'revision':r.revision,'executed':r.executed,'parent_id':r.parent_id,'reviewed_facts':r.approved,'source_id':f'S{len(out)+1}'})
    return out

def survey(question,records,matches=SURVEY_MATCHES,dense=None):
    """The closest passages of every agreement, for questions about all of them ("which contracts have a non-compete?").

    One budget cannot hold a passage from each of a hundred contracts, so there is none here: the text grows with the
    collection and is meant for a person to read, not for one model prompt. Agreements come best match first. An
    agreement without the clause still shows its closest text, so being listed proves nothing."""
    indexes=[document_index(r) for r in records]; lexical=lexical_scores(set(terms(question)),indexes)
    similarity=embeddings.similarities(question,indexes) if dense is not False else None
    groups=[]; at=0
    for n,(index,scores) in enumerate(zip(indexes,lexical)):
        size=len(index.passages)
        if not size:continue
        close=similarity[at:at+size] if similarity is not None else None; at+=size
        ranked=best_first(fuse(scores,close) if close is not None else scores)
        if close is None and not scores[ranked[0]]:continue  # no word in common with the question
        picked=Selection(indexes,math.inf)
        for i in ranked[:matches]:
            for j in (i,*(i+k for k in EXPAND)):
                if j<size and index.passages[j][0]==index.passages[i][0]:picked.add(n,j)
        groups.append((scores[best_first(scores)[0]],max(close) if close is not None else 0,evidence(records,picked)))
    order=best_first(fuse([g[0] for g in groups],[g[1] for g in groups]) if similarity is not None else [g[0] for g in groups])
    found=[groups[i][2] for i in order]
    return found,{'passages_total':sum(len(ix.passages) for ix in indexes),'passages_sent':sum(map(len,found)),'documents_total':len(records),'documents_sent':len(found),
                  'truncated':True,'characters_sent':sum(len(p['text']) for g in found for p in g),'strategy':'closest passages of each agreement'}

def retrieve(question,records,limit=120,budget=20000,per_doc_limit=None,lead_chars=1500,dense=None,expand_by=EXPAND):
    """Choose passages for a question within a character budget.

    Windows are ranked by lexical score, fused with embedding similarity when a local model is configured
    (dense=False forces lexical only). limit and per_doc_limit count windows; None gives a few matched
    documents an even share of the limit and many documents at least 3 windows each, so one repetitive agreement
    cannot crowd out the others. lead_chars reserves the
    start of each matched document, where titles, parties and dates sit and ranking rarely reaches: up front
    when few documents are in scope, after ranking otherwise. Overlapping or touching windows of a block are
    merged, so the budget counts every character once. Settings were chosen on the CUAD dev split
    (see docs/EVALUATION.md)."""
    empty={'passages_total':0,'passages_sent':0,'truncated':False}
    q=set(terms(question)); indexes=[document_index(r) for r in records]
    windows=[(n,i) for n,index in enumerate(indexes) for i in range(len(index.passages))]  # (document, window)
    if not windows:return [],empty
    named=named_documents(question,q,records,indexes)
    size=lambda n:sum(len(str(b['text'])) for b in (records[n].blocks or []) if b['text'].strip())
    # Preserve whole short documents: ranking alone loses qualifications and broad summaries.
    focused=[n for n in range(len(records)) if not named or n in named]
    complete=sum(map(size,focused))<=budget and sum(len(indexes[n].passages) for n in focused)<=limit
    picked=Selection(indexes,budget)
    if complete:
        for n in focused:
            for i in range(len(indexes[n].passages)):picked.add(n,i)
    else:
        lexical=[x for row in lexical_scores(q,indexes) for x in row]; scores=lexical; close=set()
        similarity=embeddings.similarities(question,indexes) if dense is not False else None
        if similarity is not None:
            scores=fuse(lexical,similarity)
            close={windows[i][0] for i in best_first(similarity)[:limit]}
        # A document takes part when it shares words with the question or is among the closest in meaning.
        matched=named|close|{n for (n,_),x in zip(windows,lexical) if x>0}
        if len(records)==1:matched={0}  # explicit document scope
        ranked=[k for k in best_first(scores) if windows[k][0] in matched and (similarity is not None or lexical[k]>0 or windows[k][0] in named)]
        if not ranked:ranked=[k for k in range(len(windows)) if windows[k][0] in matched]
        rounds={}
        for k in ranked:rounds.setdefault(windows[k][0],[]).append(windows[k])
        about={n:items for n,items in rounds.items() if n in named}; others={n:items for n,items in rounds.items() if n not in named}
        if about and others:
            # The question names these agreements, so they get most of the budget; the rest keeps comparisons possible.
            picked.budget=int(budget*NAMED_SHARE); fill(picked,about,indexes,int(limit*NAMED_SHARE),per_doc_limit,lead_chars,expand_by)
            picked.budget=budget; fill(picked,others,indexes,limit,per_doc_limit,lead_chars,expand_by)
        else:fill(picked,rounds,indexes,limit,per_doc_limit,lead_chars,expand_by)
    position={r.id:n for n,r in enumerate(records)}
    # Add the reviewed amendment's cited block if a selected parent's facts reference it.
    for n in picked.documents():
        for fact in records[n].approved.values():
            m=position.get(fact.get('source_agreement_id'))
            if m is None:continue
            for i,p in enumerate(indexes[m].passages):
                if p[0]==str(fact.get('evidence')):picked.add(m,i)
    selected=evidence(records,picked)
    return selected,{'passages_total':len(windows),'passages_sent':len(picked),'documents_total':len(records),'documents_sent':len(picked.documents()),'truncated':len(picked)<len(windows),
                     'characters_sent':picked.used,'character_budget':budget,'strategy':'complete source context' if complete else 'ranked passages (lexical and embedding)' if similarity is not None else 'ranked passages'}

class Selection:
    """Chosen windows, in rank order, within a budget that counts overlapping text once."""
    def __init__(self,indexes,budget):
        self.indexes=indexes; self.budget=budget; self.used=0; self.chosen={}
    def __len__(self):return len(self.chosen)
    def documents(self):return list(dict.fromkeys(n for n,_ in self.chosen))
    def add(self,n,i):
        if (n,i) in self.chosen:return False
        passages=self.indexes[n].passages; block,_,text,start=passages[i]; low,high=start,start+len(text)
        # Only direct neighbours can overlap, because the stride is more than half a window.
        if (n,i-1) in self.chosen and passages[i-1][0]==block:low=max(low,min(high,passages[i-1][3]+len(passages[i-1][2])))
        if (n,i+1) in self.chosen and passages[i+1][0]==block:high=min(high,max(low,passages[i+1][3]))
        if self.used+high-low>self.budget:return False
        self.chosen[(n,i)]=len(self.chosen); self.used+=high-low;return True
    def passages(self):
        """Merge touching windows of a block, cut at MAX_PASSAGE, and order by the best-ranked window inside."""
        runs=[]
        for n,i in sorted(self.chosen):
            block,locator,text,start=self.indexes[n].passages[i]; rank=self.chosen[(n,i)]; last=runs[-1] if runs else None
            if last and last['key']==(n,i-1) and last['block']==block and start<=last['start']+len(last['text']):
                text=text[last['start']+len(last['text'])-start:]; start=last['start']+len(last['text'])
                room=MAX_PASSAGE-len(last['text'])
                if len(text)<=room:
                    last['text']+=text; last['key']=(n,i); last['rank']=min(last['rank'],rank);continue
            if text.strip():runs.append({'key':(n,i),'n':n,'block':block,'locator':locator,'start':start,'text':text,'rank':rank})
        return [(r['n'],r['block'],r['locator'],r['start'],r['text']) for r in sorted(runs,key=lambda r:r['rank'])]

GENERIC_NAME={'fictional','example','demo','labs','lab','research'}
GENERIC_FILE=GENERIC_NAME|{'scanned','copy','final','signed','executed','draft'}

def named_parties(question,indexes):
    """Positions of agreements whose opening names a company that the question names, in full ("Antares Pharma") or by
    a first word that few agreements use ("Antares"). A company found in more than half of them, such as the
    workspace owner, tells nothing apart and is ignored."""
    asked=words(question); text=' '+' '.join(asked)+' '; full={}; short={}
    rare=max(2,len(indexes)//4); most=max(2,len(indexes)//2); seen={}
    def common(word):
        if word not in seen:seen[word]=word in STOP or word in _NOT_PARTY or word in _ROLES or word.isdigit() or sum(stem(word) in ix.terms for ix in indexes)>rare
        return seen[word]
    for n,index in enumerate(indexes):
        for party in index.parties:
            # The captured run can start too early ("April 7 2020 Bank of America"), so a tail of it counts as the name.
            tail=next((party[i:] for i in range(len(party)) if f" {' '.join(party[i:])} " in text),())
            if len(tail)>1 and not all(map(common,tail)) or len(tail)==len(party)==1 and len(tail[0])>=4 and not common(tail[0]):full.setdefault(tail,set()).add(n);continue
            for i,word in enumerate(party):
                if len(word)>=4 and word in asked and (i==0 or party[i-1] in _NOT_PARTY or party[i-1].isdigit()) and not common(word):short.setdefault(word,set()).add(n)
    covered={w for party in full for w in party}
    return {n for group in [*full.values(),*(found for word,found in short.items() if word not in covered)] if len(group)<=most for n in group}

def named_documents(question,q,records,indexes):
    """Positions of agreements the question names, by party, counterparty or file name, with their amendments."""
    rare=max(2,len(records)//4)  # a party often has an agreement, an amendment and a renewal
    distinctive=lambda word:len(word)>=3 and sum(word in ix.terms for ix in indexes)<=rare
    named=named_parties(question,indexes); by_party=bool(named)
    for n,(r,index) in enumerate(zip(records,indexes)):
        party=str(r.approved.get('counterparty',{}).get('value') or r.proposals.get('counterparty',{}).get('value') or '')
        key=set(terms(party))-GENERIC_NAME
        if (key and key<=q) or any(map(distinctive,key&q)) or r.filename.casefold() in question.casefold():named.add(n);continue
        # Before a counterparty is extracted, a distinctive file-name word that also occurs in the document's own
        # text names it too ("the Lark MTA" for "Lark Fictional Biosciences - Material Transfer Agreement.docx").
        file_words=set(terms(re.sub(r'\.[A-Za-z0-9]{1,5}$','',r.filename)))-GENERIC_FILE
        if not by_party and any(w in index.terms and distinctive(w) for w in file_words&q):named.add(n)
    ids={records[n].id for n in named}
    return named|{n for n,r in enumerate(records) if r.parent_id in ids} if named else named
