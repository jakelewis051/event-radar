"""Conservative estimated API ledger, persisted in the published feed."""
from datetime import datetime
# Integer microdollars; reserve for 53k input tokens and 2500 output tokens.
DAILY=150000
MONTHLY=5000000
RESERVE=25200
class Budget:
    def __init__(self, previous, now):
        self.day=now.date().isoformat(); self.month=self.day[:7]
        old=previous.get('ai_budget',{})
        self.days=dict(old.get('days',{})) if old.get('month')==self.month else {}
        self.days.setdefault(self.day,0)
        self.initial=sum(self.days.values())
        self.pending=0
    def reserve(self):
        if self.days[self.day]+RESERVE>DAILY or sum(self.days.values())+RESERVE>MONTHLY: return False
        self.days[self.day]+=RESERVE; self.pending+=1; return True
    def settle(self,usage):
        if not self.pending: raise ValueError('No reservation')
        self.pending-=1
        i,o=usage.get('prompt_tokens'),usage.get('completion_tokens')
        if type(i) is int and type(o) is int and i>=0 and o>=0:
            cost=(2*i+8*o+4)//5
            self.days[self.day]+=cost-RESERVE
    def summary(self,added):
        total=sum(self.days.values()); run=total-self.initial
        return dict(version='0.4.5.2',month=self.month,day=self.day,days=self.days,estimated_month_usd=total/1e6,estimated_day_usd=self.days[self.day]/1e6,estimated_run_usd=run/1e6,remaining_month_usd=max(0,MONTHLY-total)/1e6,remaining_day_usd=max(0,DAILY-self.days[self.day])/1e6,cost_per_added_event_usd=run/1e6/added if added else None,tracking='estimated since installation; not provider billing',status='ready' if self.days[self.day]+RESERVE<=DAILY and total+RESERVE<=MONTHLY else 'paused')
