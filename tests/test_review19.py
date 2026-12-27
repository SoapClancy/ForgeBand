"""From the reviews of 3630c1e and 4a1f871, as the reviewer wrote them."""
import os
import unittest

import test_page
import test_review_clean
from forgeband import device


class Slow(test_page.Script):
    def test_slow(self):
        self.js("""
            let finish;
            answer = () => new Promise(resolve => {finish=resolve});
            open("/p",1); id("line").value="第一句"; press(id("line"),"Enter");
            id("line").value="下一句"; press(id("line"),"Escape"); same(id("side").hidden,true);
            finish({done:["p"],bad:[]}); settle();
            open("/p",1); same(id("line").value,"下一句");""")


class Waiting(test_review_clean.Folder):
    def test_waiting(self):
        self.a.run('task','add','画图','--risk','低')
        self.a.run('task','claim',1)
        self.a.run('send','--to',self.b.name,'--task',1,'帮忙画图')
        self.b.run('inbox')
        f=self.put('icons','draft.svg')
        self.b.run('send','--re',self.last(self.a),'用什么颜色？我正在画')
        self.a.run('inbox')
        self.a.run('deliver',1)
        self.a.run('task','close',1,'完成')
        self.assertTrue(os.path.exists(f))

    def test_what_was_answered_or_whoever_left_does_not_keep_it(self):
        """The other side: read and settled, or nobody is there any more to wait for an answer."""
        for how in ('done', 'leave'):
            with self.subTest(how):
                self.a.run('task', 'add', '画图', '--risk', '低')
                i = self.one('SELECT max(id) FROM tasks')[0]
                self.top = os.path.join(self.project, '.forgeband', 'tmp', str(i))
                self.a.run('task', 'claim', i)
                self.a.run('send', '--to', self.b.name, '--task', i, '帮忙画图')
                self.b.run('inbox')
                self.put('icons', 'draft.svg')
                self.b.run('send', '--re', self.last(self.a), '画好了')
                self.a.run('inbox')
                if how == 'done':
                    self.a.run('done', self.last(self.b))
                else:
                    self.b.run('leave', '走了')
                    self.a.run('inbox')
                self.a.run('deliver', i)
                out = self.a.run('task', 'close', i, '完成')
                self.assertFalse(os.path.exists(self.top), out)


class Short(unittest.TestCase):
    def test_a_name_of_one_character(self):
        for name in ('测试机','甲'):
            thing,_=device.find('真机:'+name,{},'chatgpt')
            u=dict(thing=thing,name=name)
            assert device.runs(u,'xcodebuild test -destination platform=iOS,name='+name,[]),name

    def test_one_letter_only_if_it_is_the_whole_name(self):
        use = {'thing': '真机:X', 'name': '真机:X'}
        for command in ['xcodebuild -scheme Demo -destination platform=iOS,name=X test',
                        'xcrun devicectl device process launch --device X com.example.demo']:
            assert device.runs(use,command,[]),command
        for args, there in (('platform=iOS,name=X', True), ('platform=iOS,name=X,arch=arm64 -scheme A', True),
                            ('platform=iOS,name=Xaver -scheme A', False), ('-scheme X', False)):
            self.assertEqual(device.runs(use, 'xcodebuild test -destination ' + args + '\nlaunchd', []), there, args)


if __name__ == '__main__':
    unittest.main()
