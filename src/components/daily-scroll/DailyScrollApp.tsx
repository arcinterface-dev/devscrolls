import React, { useState, useEffect } from 'react';
import styles from './DailyScrollApp.module.css';

interface TaskItem {
  id: string;
  title: string;
  completed: boolean;
  priority: 'low' | 'medium' | 'high';
}

interface ReflectionItem {
  gratitude: string;
  achievement: string;
  improvement: string;
  mood: string;
}

interface DayEntry {
  date: string;
  focus: string;
  tasks: TaskItem[];
  reflection: ReflectionItem;
}

const STORAGE_KEY = 'daily_scroll_data_v1';

const MOODS = [
  { label: 'Energized', icon: '⚡' },
  { label: 'Productive', icon: '🎯' },
  { label: 'Balanced', icon: '🌿' },
  { label: 'Tired', icon: '😴' },
  { label: 'Overwhelmed', icon: '🌪️' },
];

function getTodayString(): string {
  const d = new Date();
  return d.toISOString().split('T')[0];
}

function formatDateDisplay(dateStr: string): string {
  const [y, m, d] = dateStr.split('-');
  const date = new Date(parseInt(y), parseInt(m) - 1, parseInt(d));
  return date.toLocaleDateString('en-US', {
    weekday: 'long',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

export default function DailyScrollApp() {
  const [currentDate, setCurrentDate] = useState<string>(getTodayString());
  const [entries, setEntries] = useState<Record<string, DayEntry>>({});
  const [isLoaded, setIsLoaded] = useState(false);

  // Task input states
  const [taskTitle, setTaskTitle] = useState('');
  const [taskPriority, setTaskPriority] = useState<'low' | 'medium' | 'high'>('medium');

  // Load entries
  useEffect(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEY);
      if (stored) {
        setEntries(JSON.parse(stored));
      }
    } catch (e) {
      console.error('Failed to load Daily Scroll data:', e);
    }
    setIsLoaded(true);
  }, []);

  // Save entries
  const saveEntries = (updated: Record<string, DayEntry>) => {
    setEntries(updated);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(updated));
    } catch (e) {
      console.error('Failed to save Daily Scroll data:', e);
    }
  };

  const currentEntry: DayEntry = entries[currentDate] || {
    date: currentDate,
    focus: '',
    tasks: [],
    reflection: {
      gratitude: '',
      achievement: '',
      improvement: '',
      mood: 'Productive',
    },
  };

  const updateCurrentEntry = (partial: Partial<DayEntry>) => {
    const updated = {
      ...entries,
      [currentDate]: {
        ...currentEntry,
        ...partial,
      },
    };
    saveEntries(updated);
  };

  const handleFocusChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    updateCurrentEntry({ focus: e.target.value });
  };

  const handleAddTask = (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskTitle.trim()) return;

    const newTask: TaskItem = {
      id: Date.now().toString(),
      title: taskTitle.trim(),
      completed: false,
      priority: taskPriority,
    };

    updateCurrentEntry({
      tasks: [...currentEntry.tasks, newTask],
    });

    setTaskTitle('');
  };

  const handleTaskKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      handleAddTask(e as unknown as React.FormEvent);
    }
  };

  const toggleTask = (id: string) => {
    const updatedTasks = currentEntry.tasks.map((t) =>
      t.id === id ? { ...t, completed: !t.completed } : t
    );
    updateCurrentEntry({ tasks: updatedTasks });
  };

  const deleteTask = (id: string) => {
    const updatedTasks = currentEntry.tasks.filter((t) => t.id !== id);
    updateCurrentEntry({ tasks: updatedTasks });
  };

  const updateReflection = (field: keyof ReflectionItem, val: string) => {
    updateCurrentEntry({
      reflection: {
        ...currentEntry.reflection,
        [field]: val,
      },
    });
  };

  const changeDay = (offset: number) => {
    const [y, m, d] = currentDate.split('-');
    const date = new Date(parseInt(y), parseInt(m) - 1, parseInt(d));
    date.setDate(date.getDate() + offset);
    const newDateStr = date.toISOString().split('T')[0];
    setCurrentDate(newDateStr);
  };

  const totalTasks = currentEntry.tasks.length;
  const completedTasks = currentEntry.tasks.filter((t) => t.completed).length;
  const progressPct = totalTasks === 0 ? 0 : Math.round((completedTasks / totalTasks) * 100);

  if (!isLoaded) return null;

  return (
    <div className={styles.container}>
      {/* Top Header / Navigation */}
      <header className={styles.header}>
        <div className={styles.dateNav}>
          <button 
            type="button" 
            onClick={() => changeDay(-1)} 
            className={styles.navBtn}
            title="Previous Day"
          >
            ←
          </button>
          <div className={styles.dateInfo}>
            <h2>{formatDateDisplay(currentDate)}</h2>
            {currentDate === getTodayString() && <span className={styles.todayBadge}>Today</span>}
          </div>
          <button 
            type="button" 
            onClick={() => changeDay(1)} 
            className={styles.navBtn}
            title="Next Day"
          >
            →
          </button>
        </div>

        <div className={styles.quickDateJump}>
          <input
            type="date"
            value={currentDate}
            onChange={(e) => e.target.value && setCurrentDate(e.target.value)}
            className={styles.datePickerInput}
          />
        </div>
      </header>

      {/* Main Focus Banner */}
      <section className={styles.focusCard}>
        <label htmlFor="daily-focus-input" className={styles.cardHeaderSmall}>TODAY'S MAIN FOCUS</label>
        <input
          id="daily-focus-input"
          type="text"
          className={styles.focusInput}
          placeholder="What is the one thing that will make today a victory?"
          value={currentEntry.focus}
          onChange={handleFocusChange}
        />
      </section>

      {/* Main Content Grid: Tasks & Reflection */}
      <div className={styles.workspaceGrid}>
        {/* Tasks Section */}
        <section className={styles.sectionCard}>
          <div className={styles.cardTitleBar}>
            <div className={styles.titleWithIcon}>
              <span className={styles.icon}>⚡</span>
              <h3>Action Plan</h3>
            </div>
            <div className={styles.progressBadge}>
              {completedTasks}/{totalTasks} ({progressPct}%)
            </div>
          </div>

          {/* Progress Bar */}
          <div className={styles.progressTrack}>
            <div
              className={styles.progressBar}
              style={{ width: `${progressPct}%` }}
            />
          </div>

          {/* Add Task Input Form */}
          <form onSubmit={handleAddTask} className={styles.taskForm}>
            <textarea
              className={styles.taskTextArea}
              placeholder="Add a new task or details (Ctrl+Enter to add)..."
              value={taskTitle}
              onChange={(e) => setTaskTitle(e.target.value)}
              onKeyDown={handleTaskKeyDown}
              rows={3}
            />
            <div className={styles.formMetaRow}>
              <select
                className={styles.taskSelect}
                value={taskPriority}
                onChange={(e) => setTaskPriority(e.target.value as any)}
              >
                <option value="low">🟢 Low Priority</option>
                <option value="medium">🟡 Medium Priority</option>
                <option value="high">🔴 High Priority</option>
              </select>
              <button type="submit" className={styles.taskAddBtn}>
                Add Task
              </button>
            </div>
          </form>

          {/* Task List */}
          <div className={styles.taskList}>
            {currentEntry.tasks.length === 0 ? (
              <div className={styles.emptyState}>
                No tasks logged for this day. Plan out your priorities above!
              </div>
            ) : (
              currentEntry.tasks.map((task) => (
                <div
                  key={task.id}
                  className={`${styles.taskItem} ${task.completed ? styles.taskItemCompleted : ''}`}
                >
                  <input
                    type="checkbox"
                    checked={task.completed}
                    onChange={() => toggleTask(task.id)}
                    className={styles.taskCheck}
                  />
                  <div className={styles.taskContent}>
                    <div className={styles.taskTitle}>{task.title}</div>
                    <div className={styles.taskBadges}>
                      <span className={`${styles.priorityBadge} ${styles['priority_' + task.priority]}`}>
                        {task.priority}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => deleteTask(task.id)}
                    className={styles.deleteBtn}
                    title="Delete Task"
                  >
                    ×
                  </button>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Daily Reflection & Debrief */}
        <section className={styles.sectionCard}>
          <div className={styles.cardTitleBar}>
            <div className={styles.titleWithIcon}>
              <span className={styles.icon}>🌙</span>
              <h3>Evening Debrief & Reflection</h3>
            </div>
          </div>

          {/* Mood Selector */}
          <div className={styles.moodSelectorSection}>
            <label className={styles.subLabel}>State of Mind</label>
            <div className={styles.moodList}>
              {MOODS.map((m) => (
                <button
                  type="button"
                  key={m.label}
                  onClick={() => updateReflection('mood', m.label)}
                  className={`${
                    currentEntry.reflection.mood === m.label
                      ? styles.moodBtnActive
                      : styles.moodBtn
                  }`}
                >
                  <span className={styles.moodIcon}>{m.icon}</span>
                  <span>{m.label}</span>
                </button>
              ))}
            </div>
          </div>

          {/* Reflection Prompts */}
          <div className={styles.reflectionGroup}>
            <label className={styles.subLabel}>Key Win / Achievement</label>
            <textarea
              className={styles.reflectionInput}
              rows={2}
              placeholder="What went well today?"
              value={currentEntry.reflection.achievement}
              onChange={(e) => updateReflection('achievement', e.target.value)}
            />
          </div>

          <div className={styles.reflectionGroup}>
            <label className={styles.subLabel}>Gratitude</label>
            <textarea
              className={styles.reflectionInput}
              rows={2}
              placeholder="Something or someone you are grateful for..."
              value={currentEntry.reflection.gratitude}
              onChange={(e) => updateReflection('gratitude', e.target.value)}
            />
          </div>

          <div className={styles.reflectionGroup}>
            <label className={styles.subLabel}>Adjustment / Learnings for Tomorrow</label>
            <textarea
              className={styles.reflectionInput}
              rows={2}
              placeholder="What could be streamlined or handled differently?"
              value={currentEntry.reflection.improvement}
              onChange={(e) => updateReflection('improvement', e.target.value)}
            />
          </div>
        </section>
      </div>
    </div>
  );
}
