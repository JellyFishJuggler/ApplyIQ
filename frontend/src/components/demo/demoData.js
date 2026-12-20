/* Hardcoded sample data for the guest demo window.
 * All company names are fictional. No real companies, recruiters,
 * emails, or pay details are used.
 */

export const DEMO_COMPANIES = [
  'Acme',
  'Globex',
  'Initech',
  'Umbrella',
  'Hooli',
  'Stark Labs',
  'Wayne Enterprises',
  'Soylent Corp',
  'Massive Dynamic',
  'Buy n Large',
];

export const DEMO_STATUSES = [
  'Applied',
  'Assessment',
  'Interview',
  'Rejected',
  'Ghosted',
  'Withdrawn',
];

export const DEMO_TRACKS = [
  'Engineering',
  'Design',
  'Product',
  'Marketing',
  'Sales',
];

export const DEMO_SOURCES = [
  'LinkedIn',
  'Referral',
  'Company website',
  'Indeed',
  'Cold email',
];

export const DEMO_APPLICATIONS = [
  {
    id: 1,
    company: 'Acme',
    role: 'Frontend Engineer',
    track: 'Engineering',
    source: 'LinkedIn',
    status: 'Applied',
    date: '2026-11-15',
    notes: 'Applied via referral',
  },
  {
    id: 2,
    company: 'Globex',
    role: 'Product Designer',
    track: 'Design',
    source: 'Company website',
    status: 'Assessment',
    date: '2026-11-18',
    notes: 'Take-home design challenge',
  },
  {
    id: 3,
    company: 'Initech',
    role: 'Full Stack Developer',
    track: 'Engineering',
    source: 'Indeed',
    status: 'Interview',
    date: '2026-11-20',
    notes: 'First round next week',
  },
  {
    id: 4,
    company: 'Umbrella',
    role: 'Research Scientist',
    track: 'Engineering',
    source: 'Referral',
    status: 'Rejected',
    date: '2026-11-12',
    notes: 'Not moving forward',
  },
  {
    id: 5,
    company: 'Hooli',
    role: 'Growth Manager',
    track: 'Marketing',
    source: 'Cold email',
    status: 'Ghosted',
    date: '2026-11-10',
    notes: 'No response after 2 weeks',
  },
  {
    id: 6,
    company: 'Stark Labs',
    role: 'AI Researcher',
    track: 'Engineering',
    source: 'Referral',
    status: 'Applied',
    date: '2026-11-22',
    notes: 'Just submitted',
  },
  {
    id: 7,
    company: 'Wayne Enterprises',
    role: 'Security Analyst',
    track: 'Engineering',
    source: 'LinkedIn',
    status: 'Assessment',
    date: '2026-11-19',
    notes: 'Online assessment',
  },
  {
    id: 8,
    company: 'Soylent Corp',
    role: 'Nutrition Product Manager',
    track: 'Product',
    source: 'Company website',
    status: 'Interview',
    date: '2026-11-17',
    notes: 'Final interview Friday',
  },
  {
    id: 9,
    company: 'Massive Dynamic',
    role: 'Data Scientist',
    track: 'Engineering',
    source: 'Indeed',
    status: 'Withdrawn',
    date: '2026-11-08',
    notes: 'Withdrew application',
  },
  {
    id: 10,
    company: 'Buy n Large',
    role: 'Sustainability Officer',
    track: 'Product',
    source: 'Cold email',
    status: 'Applied',
    date: '2026-11-21',
    notes: 'Applied via email',
  },
  {
    id: 11,
    company: 'Acme',
    role: 'DevOps Engineer',
    track: 'Engineering',
    source: 'LinkedIn',
    status: 'Ghosted',
    date: '2026-11-14',
    notes: 'No response',
  },
  {
    id: 12,
    company: 'Globex',
    role: 'UX Writer',
    track: 'Design',
    source: 'Referral',
    status: 'Applied',
    date: '2026-11-23',
    notes: 'Applied this morning',
  },
];

export const DEMO_LIBRARY = [
  { name: 'resume.pdf', kind: 'PDF', chunks: 12 },
  { name: 'cover-letter.md', kind: 'Markdown', chunks: 4 },
];

/* Scripted chat replies keyed by normalized user text.
 * One reply includes a chart.
 */
export const DEMO_CHAT_REPLIES = {
  'how many applications did i send this month': {
    text: 'You have sent 5 applications this month.',
  },
  'which applications need a follow-up': {
    text:
      'Follow up with Acme (Applied, Nov 15) and Stark Labs (Applied, Nov 22).',
  },
  'show my applications by status': {
    text:
      'Applied: 5 · Assessment: 2 · Interview: 2 · Rejected: 1 · Ghosted: 2 · Withdrawn: 1.',
    chart: true,
  },
  'match my resume to this jd': {
    text:
      "Based on your sample data, you're a strong match for Engineering roles at Acme and Stark Labs.",
  },
};

export const DEMO_FALLBACK_REPLY =
  "This is a sample demo. Create a free account to chat with your own data.";

/* Chat suggestion chips with leading Material Symbols icons */
export const DEMO_CHAT_CHIPS = [
  { text: 'How many applications did I send this month?', icon: 'trending_up' },
  { text: 'Which applications need a follow-up?', icon: 'schedule' },
  { text: 'Show my applications by status', icon: 'filter_list' },
  { text: "Match my resume to this JD", icon: 'description' },
];
