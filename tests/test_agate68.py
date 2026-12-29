from util import Case
class UserWords(Case):
 def test_spaces_are_not_user_words(self):
  a=self.chat('claude-1').join('--role','开发')
  old=a.run('item','add','决定','名字甲','--user','--body','用户说甲').split('#')[1].split(' ')[0]
  a.run('item','replace',old,'名字乙','--user','--body',' \t ',code=2)
  self.assertEqual(self.one('SELECT state FROM items WHERE id=?',old)[0],'open')
