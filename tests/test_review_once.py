"""A letter is sent once, also while the page is still looking for what is new."""
import unittest

import test_page


class Once(test_page.Script):
    def test_the_key_is_still_down_while_the_page_looks_again(self):
        self.js("""
            const was = globalThis.fetch; let go_on = null;
            for (const [box, form] of [["body", "write"], ["line", "reply"]]) {
                go("#/p"); if (box === "body") pick("/p", 1); else open("/p", 1);
                posts.length = 0; id(box).value = "只发一次";
                globalThis.fetch = (url, o) => url === "/data" ? new Promise(r => { go_on = () => was(url, o).then(r); }) : was(url, o);
                send(id(box));                                       // it is out, and /data has not answered yet
                const before = posts.length;
                send(id(box)); send(id(box));                        // the key repeats, or the user presses again
                const after = posts.length;
                globalThis.fetch = was; go_on(); settle();
                same([box, before, after, id(box).value], [box, 1, 1, ""]);
            }""")


for name in dir(test_page.Script):
    if name.startswith('test_'):
        setattr(Once, name, None)
del test_page

if __name__ == '__main__':
    unittest.main()
