-- Seed data for the school database
-- tables: students, subjects, criteria, practices, answers
-- This project creates and organizes practices for students at home

create table if not exists students (
    id int auto_increment primary key,
    first_name varchar(100) not null,
    last_name varchar(100) not null,
    grade_level int default 7 not null,
    enrollment_date date not null
    status tinyint default 1,
);
create table if not exists subjects (
    id int auto_increment primary key,
    grade_level int default 7 not null,
    name varchar(255) not null,
    description text,
    type varchar(100) not null
    status tinyint default 1,
);

create table if not exists criteria (
    id int auto_increment primary key,
    subject_id int not null,
    criterion_code char(1) not null,
    title varchar(255) not null,
    description text,
    max_level int not null default 8,
    date_created date not null default CURRENT_DATE,
    status tinyint default 1,
    foreign key (subject_id) references subjects(id)
);

create table if not exists practices (
    id int auto_increment primary key,
    subject_id int not null,
    criterion_id int not null,
    practice_name varchar(255) not null,
    description text,
    generation_group varchar(64),
    generation_label text,
    meta_data: json,
    status tinyint default 1,
    foreign key (subject_id) references subjects(id),
    foreign key (criterion_id) references criteria(id)
);


create table if not exists answers (
    id int auto_increment primary key,
    student_id int not null,
    subject_id int not null,
    criterion_id int not null,
    practice_id int not null,
    score int not null,
    date_recorded date not null,
    status tinyint default 1,
    foreign key (student_id) references students(id),
    foreign key (subject_id) references subjects(id),
    foreign key (criterion_id) references criteria(id),
    foreign key (practice_id) references practices(id)
);

insert into students (
    first_name,
    last_name,
    grade_level,
    enrollment_date
) values 
('Monkey', 'Default', 7, CURDATE())

insert into subjects (
    grade_level,
    name,
    description,
    type
) values
(7, 'Language & Literature Chinese', 'MYP language and literature in Mandarin with emphasis on contemporary prose study.', 'Language & Literature'),
(7, 'Language & Literature English', 'MYP language and literature in English focusing on analytical and creative writing.', 'Language & Literature'),
(7, 'Individuals & Societies', 'Integrated humanities exploring history, geography, and civics themes.', 'Individuals & Societies'),
(7, 'Sciences', 'Integrated science curriculum covering inquiry-based lab investigations.', 'Sciences'),
(7, 'Mathematics', 'MYP mathematics sequence emphasizing pattern recognition and applied problem solving.', 'Mathematics'),
(7, 'Visual Arts', 'Studio-based course developing visual art techniques and reflective practice.', 'Arts'),
(7, 'Physical & Health Education', 'Movement, fitness, and health literacy course promoting lifelong wellness habits.', 'Physical & Health Education'),
(7, 'Design', 'Project-based design cycle course centered on creating sustainable solutions.', 'Design');

insert into criteria (
    subject_id,
    criterion_code,
    title,
    description,
    max_level,
    date_created
) values
(
    (select id from subjects where name = 'Language & Literature Chinese' limit 1),
    'A',
    'Analysing',
    'Grade 7 students identify significant aspects of Mandarin literary texts and explain creator choices using textual evidence.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature Chinese' limit 1),
    'B',
    'Organizing',
    'Grade 7 students organize literary analysis with logical sequencing, coherent paragraphs, and appropriate referencing.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature Chinese' limit 1),
    'C',
    'Producing text',
    'Grade 7 students produce Mandarin texts that demonstrate clear purpose, audience awareness, and structural control.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature Chinese' limit 1),
    'D',
    'Using language',
    'Grade 7 students use targeted Mandarin vocabulary and language conventions accurately across spoken and written tasks.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature English' limit 1),
    'A',
    'Analysing',
    'Grade 7 students analyze English-language texts to identify themes, perspectives, and authorial choices.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature English' limit 1),
    'B',
    'Organizing',
    'Grade 7 students organize arguments with clear structure, cohesive devices, and accurate citation.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature English' limit 1),
    'C',
    'Producing text',
    'Grade 7 students produce analytical and creative texts that develop ideas with purposeful language choices.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Language & Literature English' limit 1),
    'D',
    'Using language',
    'Grade 7 students use appropriate register, vocabulary, and grammatical conventions in English communication.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Individuals & Societies' limit 1),
    'A',
    'Knowing and understanding',
    'Grade 7 students demonstrate knowledge of key historical, geographic, and civic concepts.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Individuals & Societies' limit 1),
    'B',
    'Investigating',
    'Grade 7 students investigate research questions, follow action plans, and gather relevant sources on global issues.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Individuals & Societies' limit 1),
    'C',
    'Communicating',
    'Grade 7 students communicate findings with logical structure, academic language, and accurate citation.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Individuals & Societies' limit 1),
    'D',
    'Thinking critically',
    'Grade 7 students evaluate evidence, identify perspectives, and justify conclusions about societal impacts.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Sciences' limit 1),
    'A',
    'Knowing and understanding',
    'Grade 7 students explain scientific concepts and apply them to familiar and unfamiliar contexts.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Sciences' limit 1),
    'B',
    'Inquiring and Designing',
    'Grade 7 students design inquiries with testable predictions, controlled variables, and safe, detailed methods.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Sciences' limit 1),
    'C',
    'Processing and Evaluating',
    'Grade 7 students process data, identify patterns and errors, and evaluate the validity of results.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Sciences' limit 1),
    'D',
    'Reflecting on the Impacts of Science',
    'Grade 7 students reflect on how science impacts communities, environments, and ethical decision-making.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Mathematics' limit 1),
    'A',
    'Knowing and understanding',
    'Grade 7 students select and apply suitable mathematical strategies to solve problems accurately.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Mathematics' limit 1),
    'B',
    'Investigating patterns',
    'Grade 7 students investigate patterns, formulate general rules, and justify reasoning with examples.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Mathematics' limit 1),
    'C',
    'Communicating',
    'Grade 7 students communicate mathematical reasoning using appropriate notation, representations, and language.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Mathematics' limit 1),
    'D',
    'Applying mathematics in real-life contexts',
    'Grade 7 students apply mathematics to real-life situations and interpret the reasonableness of solutions.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Visual Arts' limit 1),
    'A',
    'Investigating',
    'Grade 7 students investigate artists, contexts, and references to inform their creative intentions.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Visual Arts' limit 1),
    'B',
    'Developing',
    'Grade 7 students develop ideas through experimentation, refinement, and articulation of artistic intentions.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Visual Arts' limit 1),
    'C',
    'Creating/Performing',
    'Grade 7 students create artworks that demonstrate technical skill, creative choices, and purposeful presentation.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Visual Arts' limit 1),
    'D',
    'Evaluating',
    'Grade 7 students evaluate artworks and reflect on processes to inform future artistic growth.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Physical & Health Education' limit 1),
    'A',
    'Knowing and understanding',
    'Grade 7 students demonstrate knowledge of health concepts, fitness principles, and movement vocabulary.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Physical & Health Education' limit 1),
    'B',
    'Planning for performance',
    'Grade 7 students plan for performance by setting collaborative goals and outlining improvement strategies.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Physical & Health Education' limit 1),
    'C',
    'Applying and performing',
    'Grade 7 students apply skills and perform movement sequences with control, coordination, and teamwork.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Physical & Health Education' limit 1),
    'D',
    'Reflecting and improving performance',
    'Grade 7 students reflect on performance data, identify strengths and areas for growth, and adjust improvement plans.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Design' limit 1),
    'A',
    'Inquiring and analysing',
    'Grade 7 students inquire into problems, analyze user needs, and research existing products to inform design.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Design' limit 1),
    'B',
    'Developing ideas',
    'Grade 7 students develop design ideas with detailed specifications, annotated drawings, and planning documents.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Design' limit 1),
    'C',
    'Creating the solution',
    'Grade 7 students create solutions using effective processes, tools, and techniques that match the design plan.',
    8,
    CURRENT_DATE
),
(
    (select id from subjects where name = 'Design' limit 1),
    'D',
    'Evaluating',
    'Grade 7 students evaluate solutions against design criteria and reflect on opportunities for improvement.',
    8,
    CURRENT_DATE
);
