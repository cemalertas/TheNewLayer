 -- ============================================================
-- SignalForge — sources seed data
-- Run after: alembic upgrade head
-- ============================================================

-- Enable pgvector extension (idempotent)
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================================
-- RSS sources (~60 sources)
-- ============================================================
INSERT INTO sources (name, url, feed_url, category, scrape_method, scrape_interval_hours) VALUES

-- AI / ML
('Simon Willison''s Weblog',      'https://simonwillison.net',           'https://simonwillison.net/atom/everything/',                'AI/ML',              'rss', 6),
('BAIR Blog',                     'https://bair.berkeley.edu/blog',      'https://bair.berkeley.edu/blog/feed.xml',                  'AI/ML',              'rss', 6),
('Hugging Face Blog',             'https://huggingface.co/blog',         'https://huggingface.co/blog/feed.xml',                     'AI/ML',              'rss', 6),
('The Gradient',                  'https://thegradient.pub',             'https://thegradient.pub/rss/',                             'AI/ML',              'rss', 6),
('Distill.pub',                   'https://distill.pub',                 'https://distill.pub/rss.xml',                              'AI/ML',              'rss', 24),
('Google AI Blog',                'https://ai.googleblog.com',           'http://feeds.feedburner.com/blogspot/gJZg',                'AI/ML',              'rss', 6),
('OpenAI Blog',                   'https://openai.com/blog',             'https://openai.com/blog/rss.xml',                         'AI/ML',              'rss', 6),
('Andrej Karpathy Blog',          'https://karpathy.github.io',          'https://karpathy.github.io/feed.xml',                     'AI/ML',              'rss', 24),
('Sebastian Raschka Blog',        'https://sebastianraschka.com',        'https://sebastianraschka.com/rss_feed.xml',                'AI/ML',              'rss', 24),
('Ahead of AI',                   'https://magazine.sebastianraschka.com','https://magazine.sebastianraschka.com/feed',              'AI/ML',              'rss', 24),
('Lil''Log (Lilian Weng)',        'https://lilianweng.github.io',        'https://lilianweng.github.io/index.xml',                  'AI/ML',              'rss', 24),
('Last Week in AI',               'https://lastweekin.ai',               'https://lastweekin.ai/feed',                              'AI/ML',              'rss', 168),
('Import AI',                     'https://jack-clark.net',              'https://jack-clark.net/feed/',                            'AI/ML',              'rss', 168),
('The Batch (DeepLearning.AI)',    'https://www.deeplearning.ai/thebatch','https://www.deeplearning.ai/the-batch/feed/',             'AI/ML',              'rss', 168),
('ML News (Yannick Kilcher)',      'https://mlnews.dev',                  'https://mlnews.dev/feed.xml',                             'AI/ML',              'rss', 24),

-- Software Engineering
('Martin Fowler',                 'https://martinfowler.com',            'https://martinfowler.com/feed.atom',                      'Software Engineering','rss', 24),
('Dan Abramov (Overreacted)',      'https://overreacted.io',             'https://overreacted.io/rss.xml',                          'Software Engineering','rss', 24),
('Julia Evans',                   'https://jvns.ca',                     'https://jvns.ca/atom.xml',                                'Software Engineering','rss', 24),
('Hynek Schlawack',               'https://hynek.me',                    'https://hynek.me/articles/feed.atom',                     'Software Engineering','rss', 24),
('The Pragmatic Engineer',        'https://blog.pragmaticengineer.com',  'https://newsletter.pragmaticengineer.com/feed',           'Software Engineering','rss', 168),
('High Scalability',              'http://highscalability.com',          'http://feeds.feedburner.com/HighScalability',             'Software Engineering','rss', 24),
('Netflix Tech Blog',             'https://netflixtechblog.com',         'https://netflixtechblog.com/feed',                        'Software Engineering','rss', 24),
('Uber Engineering',              'https://www.uber.com/en-US/blog/engineering','https://eng.uber.com/feed/',                       'Software Engineering','rss', 24),
('Cloudflare Blog',               'https://blog.cloudflare.com',         'https://blog.cloudflare.com/rss/',                        'Software Engineering','rss', 6),
('Fly.io Blog',                   'https://fly.io/blog',                 'https://fly.io/blog/feed.xml',                            'Software Engineering','rss', 24),
('Changelog',                     'https://changelog.com',               'https://changelog.com/feed',                              'Software Engineering','rss', 24),

-- Embedded Systems / Hardware
('Interrupt (Memfault)',           'https://interrupt.memfault.com',      'https://interrupt.memfault.com/feed.xml',                 'Embedded Systems',   'rss', 24),
('Embedded Artistry',             'https://embeddedartistry.com',        'https://embeddedartistry.com/feed',                      'Embedded Systems',   'rss', 24),
('Hackaday',                      'https://hackaday.com',                'https://hackaday.com/blog/feed/',                        'Embedded Systems',   'rss', 6),
('SparkFun News',                 'https://www.sparkfun.com',            'https://www.sparkfun.com/news/rss',                      'Embedded Systems',   'rss', 24),
('Adafruit Blog',                 'https://blog.adafruit.com',           'https://blog.adafruit.com/feed/',                        'Embedded Systems',   'rss', 6),
('CNX Software',                  'https://www.cnx-software.com',        'https://www.cnx-software.com/feed/',                     'Embedded Systems',   'rss', 6),
('Zephyr Project Blog',           'https://zephyrproject.org/blog',      'https://zephyrproject.org/feed/',                        'Embedded Systems',   'rss', 24),
('EEVblog',                       'https://www.eevblog.com',             'https://www.eevblog.com/feed/',                          'Embedded Systems',   'rss', 24),
('All About Circuits',            'https://www.allaboutcircuits.com',    'https://www.allaboutcircuits.com/rss/',                  'Embedded Systems',   'rss', 24),
('Embedded.fm Podcast',           'https://embedded.fm',                 'https://embedded.fm/rss',                                'Embedded Systems',   'rss', 168),
('The Embedded Muse',             'http://www.ganssle.com/tem-newsletter.htm','http://www.ganssle.com/rss.xml',                    'Embedded Systems',   'rss', 168),

-- CS Theory / Academia
('Quanta Magazine',               'https://www.quantamagazine.org',      'https://api.quantamagazine.org/feed/',                   'CS Theory',          'rss', 24),
('ACM Queue',                     'https://queue.acm.org',               'https://queue.acm.org/rss/feeds/queuecontent.xml',       'CS Theory',          'rss', 24),
('Schneier on Security',          'https://www.schneier.com',            'https://www.schneier.com/blog/atom.xml',                 'CS Theory',          'rss', 24),
('Morning Paper',                 'https://blog.acolyer.org',            'https://blog.acolyer.org/feed/',                         'CS Theory',          'rss', 24),
('Papers We Love Blog',           'https://paperswelove.org',            'https://paperswelove.org/feed.xml',                      'CS Theory',          'rss', 168),
('arXiv CS (daily)',              'https://arxiv.org/list/cs/new',       'https://arxiv.org/rss/cs',                               'CS Theory',          'rss', 24),
('arXiv AI (daily)',              'https://arxiv.org/list/cs.AI/new',    'https://arxiv.org/rss/cs.AI',                            'AI/ML',              'rss', 24),

-- General Tech / Aggregators
('Hacker News',                   'https://news.ycombinator.com',        'https://news.ycombinator.com/rss',                       'General Tech',       'rss', 1),
('Ars Technica',                  'https://arstechnica.com',             'https://feeds.arstechnica.com/arstechnica/index',        'General Tech',       'rss', 6),
('IEEE Spectrum',                 'https://spectrum.ieee.org',           'https://spectrum.ieee.org/feeds/feed.rss',               'General Tech',       'rss', 6),
('MIT Technology Review',         'https://www.technologyreview.com',    'https://www.technologyreview.com/feed/',                 'General Tech',       'rss', 6),
('The Register',                  'https://www.theregister.com',         'https://www.theregister.com/headlines.atom',             'General Tech',       'rss', 6),
('Wired',                         'https://www.wired.com',               'https://www.wired.com/feed/rss',                         'General Tech',       'rss', 6),
('TechCrunch',                    'https://techcrunch.com',              'https://techcrunch.com/feed/',                           'General Tech',       'rss', 6),
('VentureBeat',                   'https://venturebeat.com',             'https://venturebeat.com/feed/',                          'General Tech',       'rss', 6),
('Lobsters',                      'https://lobste.rs',                   'https://lobste.rs/rss',                                  'General Tech',       'rss', 1),
('DEV Community',                 'https://dev.to',                      'https://dev.to/feed',                                    'Software Engineering','rss', 6),
('InfoQ',                         'https://www.infoq.com',               'https://feed.infoq.com',                                 'Software Engineering','rss', 6),

-- ============================================================
-- HTML sources (~25 sources, need article_selector)
-- ============================================================
INSERT INTO sources (name, url, category, scrape_method, article_selector, scrape_interval_hours) VALUES

('Y Combinator Blog',            'https://www.ycombinator.com/blog',    'General Tech',       'html', 'article, .blog-post',                    24),
('TLDR Newsletter',              'https://tldr.tech/tech',              'General Tech',       'html', '.newsletter-item, article',              24),
('Product Hunt',                 'https://www.producthunt.com/posts',   'General Tech',       'html', '[data-test="post-item"]',                6),
('GitHub Trending',              'https://github.com/trending',         'Software Engineering','html', 'article.Box-row',                       6),
('Semantic Scholar',             'https://www.semanticscholar.org',     'AI/ML',              'html', '.cl-paper-row',                          24),
('Papers With Code (trending)',  'https://paperswithcode.com',          'AI/ML',              'html', '.infinite-container .row',              24),
('Towards Data Science',         'https://towardsdatascience.com',      'AI/ML',              'html', 'article',                               6),
('The New Stack',                'https://thenewstack.io',              'Software Engineering','html', 'article.storylist-item',                6),
('Dzone',                        'https://dzone.com',                   'Software Engineering','html', 'article.article-item',                  6),
('Stack Overflow Blog',          'https://stackoverflow.blog',          'Software Engineering','html', 'article',                               24),
('AWS Architecture Blog',        'https://aws.amazon.com/blogs/architecture','Software Engineering','html','article',                          24),
('Google Cloud Blog',            'https://cloud.google.com/blog',       'Software Engineering','html', '.article-card',                         24),
('Microsoft DevBlogs',           'https://devblogs.microsoft.com',      'Software Engineering','html', 'article',                               24),
('AnandTech',                    'https://www.anandtech.com',           'Embedded Systems',   'html', '.article',                               24),
('Electronics Weekly',           'https://www.electronicsweekly.com',   'Embedded Systems',   'html', 'article.post',                           24),
('Tom''s Hardware',              'https://www.tomshardware.com',        'Embedded Systems',   'html', 'article.listing',                        6),
('SemiAnalysis',                 'https://semianalysis.com',            'Embedded Systems',   'html', 'article',                               168),
('Silicon Angle',                'https://siliconangle.com',            'General Tech',       'html', '.post-title',                            6),
('Protocol (archive)',           'https://www.protocol.com',            'General Tech',       'html', 'article',                               24),
('The Information (public)',     'https://www.theinformation.com/articles','General Tech',    'html', 'article',                               24),

-- ============================================================
-- Playwright sources (~15 sources, JavaScript-heavy)
-- ============================================================
INSERT INTO sources (name, url, category, scrape_method, article_selector, scrape_interval_hours) VALUES

('Reddit r/MachineLearning',     'https://www.reddit.com/r/MachineLearning/hot.json', 'AI/ML',           'playwright', '.Post',       6),
('Reddit r/embedded',            'https://www.reddit.com/r/embedded/hot',             'Embedded Systems', 'playwright', '.Post',       6),
('Reddit r/programming',         'https://www.reddit.com/r/programming/hot',          'Software Engineering','playwright','.Post',     6),
('Substack Explore (Tech)',      'https://substack.com/explore/technology',            'General Tech',    'playwright', 'article',     24),
('Morning Brew Tech',            'https://www.morningbrew.com/daily',                 'General Tech',    'playwright', '.story',      24),
('Stratechery (public)',         'https://stratechery.com',                           'General Tech',    'playwright', 'article',    168),
('Exponential View',             'https://www.exponentialview.co',                    'General Tech',    'playwright', 'article',    168),
('Ben Evans Blog',               'https://www.ben-evans.com',                         'General Tech',    'playwright', '.post',      168),
('Gartner Insights (public)',    'https://www.gartner.com/en/articles',               'General Tech',    'playwright', 'article',     24),
('CB Insights (public)',         'https://www.cbinsights.com/research',               'General Tech',    'playwright', '.research-item',24),
('Benchmark Capital Blog',       'https://benchmark.com',                             'General Tech',    'playwright', 'article',    168),
('a16z Blog',                   'https://a16z.com/news-content',                     'General Tech',    'playwright', '.article-card',24),
('First Round Review',           'https://review.firstround.com',                     'General Tech',    'playwright', 'article',    168),
('Y Combinator Startup School',  'https://www.startupschool.org/library',             'General Tech',    'playwright', '.course-item', 168),
('MIT CSAIL News',               'https://www.csail.mit.edu/news',                    'CS Theory',       'playwright', '.views-row',   24);
