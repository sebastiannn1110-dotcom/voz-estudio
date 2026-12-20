"""Optional, explicit local Studio grants. Never erase or relabel attempts."""
from server.store import now

MAX_EXTRA=554
KIND='studio-budget-grant'

def voice_limit(store,iteration,base):
    if (iteration,base)!=('V3',200):return base
    total=base
    for row in reversed(store.all(KIND)):
        extra=row.get('additional')
        if (row.get('iteration')!=iteration or row.get('previous_limit')!=total or
            row.get('confirmed') is not True or type(extra) is not int or
            not 1<=extra<=base+MAX_EXTRA-total or row.get('id')!=f'{iteration}-{total}'):
            break
        total+=extra
    return total

def authorize(store,iteration,base,body,Error):
    if (iteration,base)!=('V3',200):
        raise Error(409,'unavailable','Esta ampliación solo corresponde al estudio V3.')
    with store.lock:
        previous=voice_limit(store,iteration,base)
        delta=body.get('additional')
        if (set(body)!={'previous_limit','additional','confirmed'} or body.get('confirmed') is not True
            or type(body.get('previous_limit')) is not int or type(delta) is not int or delta<1):
            raise Error(422,'confirmation_required','Indica la cantidad y confirma la ampliación.')
        if body['previous_limit']!=previous:
            raise Error(409,'changed_limit','El límite cambió. Comprueba el saldo actualizado.')
        if previous+delta>base+MAX_EXTRA:
            raise Error(422,'outside_limit','La ampliación excede el máximo propuesto para esta ronda.')
        used=sum(a.get('iteration')==iteration for a in store.all('attempt'))
        record=dict(body,id=f'{iteration}-{previous}',iteration=iteration,
                    reserved_at_grant=used,confirmed_at=now(),scope='local_tts_asr')
        store.insert_many([(KIND,record)])
        return dict(development_limit=previous+delta,development_reserved=used,
                    development_remaining=max(0,previous+delta-used))
