import json, os
import test_sims as f
class Extra(f.Kept):
    def expired_pair(self):
        self.x.run('end')
        self.later(1900)

    def test_missing_pairs(self):
        self.expired_pair()
        self.runs(f.test(9,self.t,where='id='+f.WATCH_2))
        path=os.path.join(self.tmp,'sims')
        with open(path) as src:
            d=json.load(src)
        del d['pairs']
        with open(path,'w') as dst:
            json.dump(d,dst)
        self.asks(2)

    def test_partial_ps(self):
        self.expired_pair()
        with open(os.path.join(self.tmp,'programs'),'w') as dst:
            json.dump({1:f.Program(0,0,'launchd'),**f.app(9,5,self.t)},dst)
        self.asks(2)

    def test_watch_name(self):
        self.expired_pair()
        line='xcodebuild -scheme S -destination platform=watchOS Simulator,name='
        self.runs({9:f.Program(1,self.t,line+f.NAMES[f.WATCH_2]+' test')})
        self.asks(2)

    def test_watch_id(self):
        self.expired_pair()
        self.runs(f.test(9,self.t,where='id='+f.WATCH_2))
        self.asks(2)
