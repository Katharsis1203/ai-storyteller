"""Offline demonstration grammar. This module is never consulted for live interpretation."""
import re

from interpreter_context import Candidate, Interpretation
from interpreter_review import absent_scenery, command_label
from modifiers import Modifier, padding_proposal
from rules import INJURY_GUIDE


def demo_interpretation(action, game, world):
    hints = world["_targets"]
    thrown=re.fullmatch(r"(?:i )?(?:throw|hurl|toss|fling) (?:the |my )?([a-z ]+?)(?: (?:at|against) (?:the )?(?:cell )?([a-z -]+?))?(?: with (?:all my strength|full force|maximum effort)| as hard as i can)?[.!]?",action.strip(),re.I)
    if thrown:
        name,target=thrown[1].lower(),thrown[2].lower() if thrown[2] else None
        tool=next((key for key in game['state']['inventory'] if name in [
            key.replace('_',' '),world['items'].get(key,'').lower(),
            *world.get('features',{}).get(key,{}).get('pickup_names',[])]),name.replace(' ','_'))
        cmd={'type':'throw','item':tool,'target':hints.get(target,target)}
        parsed=Interpretation(actions=[Candidate(label=command_label(cmd,world),evidence=action,
            classification='explicit',command=cmd,explanation='Throw a held object at a surface.')])
        return parsed
    if padding_proposal(action) and re.search(r"\bi punch (?:the )?wall(?: again)?[.!]?$",action.strip(),re.I):
        cmd={'type':'apply_force','target':'wall','method':'strike'}
        parsed=Interpretation(actions=[Candidate(label='Punch wall',evidence=action,
            classification='explicit',command=cmd,explanation='Punch with attempted hand protection.')])
        return parsed
    if re.fullmatch(r"i punch the wall (?:with all my strength|as hard as i can)[.!]?",action.strip(),re.I):
        cmd={'type':'apply_force','target':'wall','method':'strike','effort':'maximum'}
        parsed=Interpretation(actions=[Candidate(label='Punch wall',evidence=action,
            classification='explicit',command=cmd,explanation='Explicit full-force impact.')])
        return parsed
    contact=re.fullmatch(r"(?:i )?(hit|strike|punch|charge|push|pull) (?:into )?(?:the )?(?:cell )?(\w+)(?: with (?:my |the )?([a-z ]+))?[.!]?",action.strip(),re.I)
    if contact and contact[2].lower() in world['locations'][game['state']['location']].get('hard_surfaces',{}):
        method=contact[1].lower()
        tool=None
        if contact[3]:
            name=contact[3].lower()
            tool=next((k for k,f in world.get('features',{}).items() if name in f.get('pickup_names',[])),name)
        cmd={'type':'apply_force','target':contact[2].lower(),'method':'strike' if method in ('hit','punch') else method,'tool':tool}
        parsed=Interpretation(actions=[Candidate(label=command_label(cmd,world),evidence=action,
            classification='explicit',command=cmd,explanation='Direct contact with a known surface.')])
        return parsed
    if game['state']['location']=='cell':
        force_examples = {
            'i pull the rusted bar': ('rusted_bar','pull',[]),
            'i brace my foot against the door and pull the rusted bar': ('rusted_bar','pull',[]),
            'i wrap cloth around my hands and pull the rusted bar': ('rusted_bar','pull',[{'kind':'cloth_grip','item':'cloth','evidence':'I wrap cloth around my hands'}]),
            'i charge the rusted bar': ('rusted_bar','charge',[]),
            'i strike the rusted bar': ('rusted_bar','strike',[]),
            'i pull out the loose brick': ('loose_brick','pull',[]),
        }
        example = action.strip().lower().rstrip('.!')
        first = re.sub(r' and (?:then )?pick it up$', '', example)
        force = force_examples.get(first)
        named = re.fullmatch(r"(?:i )?(pull|push|strike|charge|bend) (?:the )?([a-z -]+)", first)
        if not force and named and named[2] in hints:
            force = (hints[named[2]],named[1],[])
        if force:
            target,method,details=force
            cmd={'type':'apply_force','target':target,'method':method,'discretionary':details}
            parsed=Interpretation(actions=[Candidate(label=command_label(cmd,world),evidence=action,
                classification='explicit',command=cmd,explanation='Exact scripted force example.')])
            if first.startswith("i brace my foot against the door"):
                parsed.actions[0].modifiers.append(Modifier(
                    affected_outcome="force", basis="technique", direction="increase",
                    magnitude="moderate", evidence="I brace my foot against the door",
                    justification="Foot support helps transfer body weight into the pull."))
            if first != example:
                take={'type':'pickup','target':target}
                parsed.actions.append(Candidate(label=command_label(take,world),evidence=action,
                    classification='explicit',command=take,explanation='Pick up the object after detachment.'))
            return parsed
        examples = {
            'i fall backwards onto the stone floor': ('impact','floor','minor'),
            'i scrape my knee against the wall': ('abrasion','wall','trivial'),
            'i bump my elbow against the door': ('impact','door','trivial'),
        }
        match = examples.get(action.strip().lower().rstrip('.!'))
        if match:
            cause,surface,severity=match
            cmd={'type':'injury','cause':cause,'surface':surface,'severity':severity}
            parsed=Interpretation(actions=[Candidate(label=command_label(cmd,world),evidence=action,
                classification='explicit',command=cmd,explanation=INJURY_GUIDE[severity]['examples'])])
            return parsed
    if re.match(r"^(?:i )?(?:try to )?(?:sit|lie|light|use|take|open|ask|talk|climb|reach)\b",action.strip(),re.I) and absent_scenery(action, world):
        parsed=Interpretation(actions=[Candidate(label='Missing target',evidence=action,classification='unavailable',explanation='The cell lacks the requested person or object.')])
    elif game['state']['location']=='inn' and action.lower().strip().rstrip('.!?') in {'i could do with a beer','maybe buy a beer'}:
        parsed=Interpretation.model_validate({'actions':[{'label':'Order a beer','evidence':action,'classification':'ambiguous','explanation':'This may express a desire rather than an order.','command':{'type':'buy','product':'beer','quantity':1}}]})
    else:
        parsed=Interpretation(actions=[],clarification=None)
    return parsed
