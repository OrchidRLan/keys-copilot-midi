using System;
using System.Collections.Generic;

namespace KeysCopilot.Midi
{
    /// <summary>A catalog entry. A sound may have a preview without being assignable.</summary>
    internal sealed class WheelItem
    {
        internal string id { get; }
        internal string source { get; }
        internal string name { get; }
        internal string hint { get; }
        internal bool available { get; }
        internal bool previewable { get; }

        internal WheelItem(string id, string source, string name, string hint, bool available, bool previewable)
        {
            this.id = id;
            this.source = source;
            this.name = name;
            this.hint = hint;
            this.available = available;
            this.previewable = previewable;
        }
    }

    /// <summary>
    /// One trigger hold. Times are unscaled seconds since press. The host owns capture,
    /// audio and persistence. Only a non-null Release result authorizes a sound change.
    /// </summary>
    internal sealed class SoundWheel
    {
        private const float k_Notch = 42f;
        private const float k_SourceStep = 54f;
        private const float k_Hold = .18f;
        private const float k_PreviewDelay = .30f;
        private readonly List<List<WheelItem>> m_Groups = new List<List<WheelItem>>();
        private readonly Dictionary<string, (int group, int slot)> m_ById =
            new Dictionary<string, (int, int)>(StringComparer.Ordinal);
        private readonly int[] m_Positions;
        private readonly string m_InitialId;
        private float m_LastX;
        private float m_LastY;
        private float m_OriginX;
        private float m_OriginY;
        private float m_FocusTime;
        private bool m_Previewed;
        private int m_StickDirection;
        private float m_StickStart;
        private float m_RepeatAt;

        internal int sourceIndex { get; private set; }
        internal int sourceCount => m_Groups.Count;
        internal int index => sourceCount == 0 ? 0 : m_Positions[sourceIndex];
        internal int count => sourceCount == 0 ? 0 : m_Groups[sourceIndex].Count;
        internal WheelItem current => count == 0 ? null : m_Groups[sourceIndex][index];
        internal float fraction { get; private set; }
        internal bool changed => current != null && current.id != m_InitialId;
        internal bool active { get; private set; }

        internal SoundWheel(IReadOnlyList<WheelItem> items, string initialId)
        {
            var groups = new Dictionary<string, int>(StringComparer.Ordinal);
            foreach (var item in items)
            {
                if (item == null || string.IsNullOrWhiteSpace(item.id) || string.IsNullOrWhiteSpace(item.source)
                    || m_ById.ContainsKey(item.id))
                    continue;

                if (!groups.TryGetValue(item.source, out int group))
                {
                    group = m_Groups.Count;
                    groups.Add(item.source, group);
                    m_Groups.Add(new List<WheelItem>());
                }
                m_ById.Add(item.id, (group, m_Groups[group].Count));
                m_Groups[group].Add(item);
            }

            m_Positions = new int[sourceCount];
            active = sourceCount != 0;
            if (initialId != null && m_ById.TryGetValue(initialId, out var position))
            {
                sourceIndex = position.group;
                m_Positions[sourceIndex] = position.slot;
            }
            // A removed preset must never cause an untouched release to write the fallback.
            m_InitialId = current?.id;
        }

        /// <summary>Five reusable cards. Empty positions in small groups return null.</summary>
        internal WheelItem At(int offset)
        {
            if (count == 0 || Math.Abs((long)offset) > 2 || offset < -(count - 1) / 2 || offset > count / 2)
                return null;
            return m_Groups[sourceIndex][Wrap(index, offset, count)];
        }

        /// <summary>Pointer displacement from the initial press, in panel pixels. Left advances the ring.</summary>
        internal void Drag(float x, float y, float now)
        {
            if (!active || !Finite(x) || !Finite(y)) return;
            m_LastX = x;
            m_LastY = y;
            float horizontal = m_OriginX - x;
            float vertical = y - m_OriginY;

            // Only the dominant axis can spend a gesture segment. A completed step
            // establishes a new baseline so one hold can change source and then tone.
            if (Math.Abs(vertical) > Math.Abs(horizontal))
            {
                fraction = 0;
                if (Math.Abs(vertical) >= k_SourceStep)
                    Step(0, (int)(vertical / k_SourceStep), now);
                return;
            }
            if (count == 1) return;
            float travel = horizontal / k_Notch;
            // At an exact half-notch, repeated samples must not oscillate between both names.
            int turns = (int)Math.Floor(travel + .5f);
            fraction = travel - turns;
            if (turns == 0) return;
            m_OriginX -= turns * k_Notch;
            m_OriginY = y;
            Move(turns, 0, now);
        }

        /// <summary>Signed notches. Positive values advance, with wraparound in either direction.</summary>
        internal void Step(int sounds, int sources, float now)
        {
            if (!active || (sounds == 0 && sources == 0)) return;
            Recenter();
            Move(sounds, sources, now);
        }

        /// <summary>Focus a search result without applying it. Stale or unavailable IDs have no effect.</summary>
        internal void Jump(string id, float now)
        {
            if (!active || id == null || !m_ById.TryGetValue(id, out var position)
                || !m_Groups[position.group][position.slot].available)
                return;
            Step(position.slot - m_Positions[position.group], position.group - sourceIndex, now);
        }

        /// <summary>Sample every frame. Flick vertically to switch source. Hold right to advance faster.</summary>
        internal void Stick(float x, float y, float now)
        {
            if (!active || !Finite(x) || !Finite(y)) return;
            float strength = Math.Max(Math.Abs(x), Math.Abs(y));
            if (strength < .35f) m_StickDirection = 0;
            if (strength < .65f) return;

            int direction = Math.Abs(x) >= Math.Abs(y) ? Math.Sign(x) : -2 * Math.Sign(y);
            if (direction != m_StickDirection)
            {
                m_StickDirection = direction;
                m_StickStart = now;
                m_RepeatAt = now + .28f;
                if (Math.Abs(direction) == 2) Step(0, direction / 2, now);
                else Step(direction, 0, now);
                return;
            }

            if (Math.Abs(direction) == 2 || now < m_RepeatAt) return;
            float held = now - m_StickStart;
            bool fast = held > 1f && strength > .87f;
            int stride = fast && held > 2f ? Math.Max(1, Math.Min(40, count / 100)) : 1;
            Step(direction * stride, 0, now);
            m_RepeatAt = now + (fast ? .065f : .14f);
        }

        /// <summary>Returns a preview request once per settled selection, even if called every frame.</summary>
        internal WheelItem Preview(float now)
        {
            if (!active || m_Previewed || !current.previewable || now < m_FocusTime + k_PreviewDelay)
                return null;
            m_Previewed = true;
            return current;
        }

        internal WheelItem Release(float now)
        {
            if (!active) return null;
            active = false;
            fraction = 0;
            return now >= k_Hold && changed && current.available ? current : null;
        }

        internal void Cancel()
        {
            active = false;
            fraction = 0;
        }

        private void Move(int sounds, int sources, float now)
        {
            var before = current;
            sourceIndex = Wrap(sourceIndex, sources, sourceCount);
            m_Positions[sourceIndex] = Wrap(index, sounds, count);
            if (before == current) return;
            m_FocusTime = now;
            m_Previewed = false;
        }

        private void Recenter()
        {
            m_OriginX = m_LastX;
            m_OriginY = m_LastY;
            fraction = 0;
        }

        private static int Wrap(int start, int delta, int length)
        {
            long offset = ((long)start + delta) % length;
            return (int)(offset < 0 ? offset + length : offset);
        }

        private static bool Finite(float value) => !float.IsInfinity(value) && !float.IsNaN(value);
    }
}
