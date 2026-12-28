//! How a language counts: a catalog's Plural-Forms expression ("n != 1", "n%10==1 &&
//! n%100!=11 ? 0 : …"), C's operators over the count n.

#[derive(Debug, Clone)]
enum Node {
    N,
    Num(u64),
    Not(Box<Node>),
    Two(&'static str, Box<Node>, Box<Node>),
    If(Box<Node>, Box<Node>, Box<Node>),
}

#[derive(Debug, Clone)]
pub struct Rule(Node);

const LEVELS: [&[&str]; 6] = [&["||"], &["&&"], &["==", "!="], &["<=", ">=", "<", ">"], &["+", "-"], &["*", "/", "%"]];

struct Parser<'a> {
    s: &'a [u8],
    i: usize,
}

impl Parser<'_> {
    fn space(&mut self) {
        while self.i < self.s.len() && self.s[self.i].is_ascii_whitespace() {
            self.i += 1;
        }
    }

    fn take(&mut self, word: &str) -> bool {
        self.space();
        if self.s[self.i..].starts_with(word.as_bytes()) {
            self.i += word.len();
            true
        } else {
            false
        }
    }

    fn ternary(&mut self) -> Result<Node, String> {
        let cond = self.level(0)?;
        if self.take("?") {
            let yes = self.ternary()?;
            if !self.take(":") {
                return Err("a ? with no :".into());
            }
            let no = self.ternary()?;
            return Ok(Node::If(Box::new(cond), Box::new(yes), Box::new(no)));
        }
        Ok(cond)
    }

    fn level(&mut self, l: usize) -> Result<Node, String> {
        if l == LEVELS.len() {
            return self.unary();
        }
        let mut left = self.level(l + 1)?;
        'more: loop {
            for op in LEVELS[l] {
                // "<" is not the start of "<=", nor "!" of "!=": the longer are listed first.
                if self.take(op) {
                    let right = self.level(l + 1)?;
                    left = Node::Two(op, Box::new(left), Box::new(right));
                    continue 'more;
                }
            }
            return Ok(left);
        }
    }

    fn unary(&mut self) -> Result<Node, String> {
        self.space();
        if self.s[self.i..].starts_with(b"!") && !self.s[self.i..].starts_with(b"!=") {
            self.i += 1;
            return Ok(Node::Not(Box::new(self.unary()?)));
        }
        if self.take("(") {
            let inner = self.ternary()?;
            if !self.take(")") {
                return Err("a ( with no )".into());
            }
            return Ok(inner);
        }
        if self.take("n") {
            return Ok(Node::N);
        }
        let start = self.i;
        while self.i < self.s.len() && self.s[self.i].is_ascii_digit() {
            self.i += 1;
        }
        if start == self.i {
            return Err(format!("not a way of counting, at {:?}", String::from_utf8_lossy(&self.s[start..])));
        }
        std::str::from_utf8(&self.s[start..self.i]).unwrap().parse().map(Node::Num).map_err(|e| e.to_string())
    }
}

impl Rule {
    pub fn parse(source: &str) -> Result<Self, String> {
        let mut p = Parser { s: source.as_bytes(), i: 0 };
        let node = p.ternary()?;
        p.space();
        if p.i != p.s.len() {
            return Err(format!("not a way of counting: {source:?}"));
        }
        Ok(Rule(node))
    }

    /// Which form the count `n` takes.
    pub fn of(&self, n: u64) -> u64 {
        fn go(node: &Node, n: u64) -> u64 {
            match node {
                Node::N => n,
                Node::Num(v) => *v,
                Node::Not(a) => (go(a, n) == 0) as u64,
                Node::If(c, a, b) => if go(c, n) != 0 { go(a, n) } else { go(b, n) },
                Node::Two(op, a, b) => {
                    let (x, y) = (go(a, n), go(b, n));
                    match *op {
                        "||" => (x != 0 || y != 0) as u64,
                        "&&" => (x != 0 && y != 0) as u64,
                        "==" => (x == y) as u64,
                        "!=" => (x != y) as u64,
                        "<=" => (x <= y) as u64,
                        ">=" => (x >= y) as u64,
                        "<" => (x < y) as u64,
                        ">" => (x > y) as u64,
                        "+" => x.wrapping_add(y),
                        "-" => x.wrapping_sub(y),
                        "*" => x.wrapping_mul(y),
                        "/" => x.checked_div(y).unwrap_or(0),
                        _ => x.checked_rem(y).unwrap_or(0),
                    }
                }
            }
        }
        go(&self.0, n)
    }
}
