import os
import test_sims as f
class More(f.Kept):
    def test_same_owner(self):
        self.x.run('end')
        self.later(1900)
        self.opened((f.PHONE_2,5),(f.WATCH_2,6))
        self.later(60)
        self.x.run('device','claim',f.PHONE_2,'--for','新任务',code=2)

    def test_after_sleep(self):
        self.x.run('end')
        self.later(2400)
        self.later(9000)
        with open(os.path.join(self.tool,'forgeband','base.py'),'a') as src:
            src.write('\ndef woke(): return %r\n'%self.t)
        self.later(60)
        self.opened((f.PHONE_2,5),(f.WATCH_2,6))
        self.beat()
        self.later(1900)
        self.asks(2)

    def test_delayed_watch(self):
        self.x.run('end')
        self.later(1900)
        self.runs(f.booted(f.WATCH_2,6,self.t),f.test(9,self.up+60,where='id='+f.WATCH_2))
        self.beat()
        self.assertGreater(self.until(f.WATCH_2),self.t)
