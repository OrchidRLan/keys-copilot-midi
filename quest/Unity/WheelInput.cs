using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.UIElements;

namespace KeysCopilot.Midi.UI
{
    /// <summary>Connects a captured instrument icon to a replaceable sound catalog and audition host.</summary>
    internal sealed class WheelInput : IDisposable
    {
        internal enum Trigger { Pointer, Held, Releasing, Released, Lost }

        private readonly Button m_Button;
        private readonly Func<WheelOrbit> m_CreateView;
        private readonly Action m_Begin;
        private readonly Func<Trigger> m_Trigger;
        private readonly Func<string, bool, Task<List<WheelItem>>> m_Load;
        private readonly Func<string> m_Current;
        private readonly Func<WheelItem, Task> m_Preview;
        private readonly Func<WheelItem, Task> m_Apply;
        private readonly Action<string> m_Notify;
        private readonly IReadOnlyList<WheelItem> m_Fallback;
        private WheelOrbit m_View;
        private SoundWheel m_Wheel;
        private TouchScreenKeyboard m_Search;
        private string m_Query = "";
        private int m_Pointer = -1;
        private int m_Generation;
        private int m_PreviewGeneration;
        private float m_Start;
        private bool m_Open;
        private bool m_Saving;
        private bool m_Tracking;
        private bool m_Loading;
        private bool m_Refresh;
        private bool m_Disposed;
        private bool m_Sounding;
        private string m_Status;
        private Vector2 m_Origin;
        private Vector2 m_Drag;
        private Task m_PreviewTask = Task.CompletedTask;

        internal bool active => m_Pointer >= 0 || m_Saving || m_Search != null;
        internal bool held => m_Pointer >= 0;
        private float elapsed => Time.unscaledTime - m_Start;

        internal WheelInput(Button button, Func<WheelOrbit> createView, Action begin,
            Func<Trigger> trigger, IReadOnlyList<WheelItem> fallback, Func<string> current,
            Func<string, bool, Task<List<WheelItem>>> load, Func<WheelItem, Task> preview,
            Func<WheelItem, Task> apply, Action<string> notify)
        {
            m_Button = button;
            m_CreateView = createView;
            m_Begin = begin;
            m_Trigger = trigger;
            m_Fallback = fallback;
            m_Current = current;
            m_Load = load;
            m_Preview = preview;
            m_Apply = apply;
            m_Notify = notify;
            button.clickable = null;
            button.tooltip = "Tap to search · Hold to browse";
            button.RegisterCallback<PointerDownEvent>(Down);
            button.RegisterCallback<PointerMoveEvent>(Move);
            button.RegisterCallback<PointerUpEvent>(Up);
            button.RegisterCallback<PointerCancelEvent>(Cancelled);
            button.RegisterCallback<PointerCaptureOutEvent>(Lost);
        }

        private void Down(PointerDownEvent evt)
        {
            if (evt.button != 0 || active || m_Disposed) return;
            m_Pointer = evt.pointerId;
            m_Origin = evt.localPosition;
            m_Drag = Vector2.zero;
            m_Tracking = m_Open = false;
            m_Status = null;
            m_Start = Time.unscaledTime;
            m_Button.CapturePointer(m_Pointer);
            evt.StopPropagation();
            m_Begin();
            m_Wheel = new SoundWheel(m_Fallback, m_Current());
            Load(++m_Generation);
        }

        private async void Load(int generation)
        {
            m_Loading = true;
            try
            {
                var results = await m_Load(m_Query, m_Refresh);
                if (generation != m_Generation || !held) return;
                m_Refresh = false;
                // A late PC response must never change the sound beneath a moving hand.
                if (m_Wheel.changed || Mathf.Abs(m_Drag.x) > 18) return;
                if (results.Count == 0)
                {
                    m_Status = "No matches · Tap to edit";
                    if (m_Query.Length != 0) m_Wheel.Cancel();
                    return;
                }
                var next = new SoundWheel(results, m_Current());
                StopPreview();
                m_Wheel = next;
            }
            catch (Exception)
            {
                if (generation == m_Generation)
                {
                    m_Status = "PC library offline";
                    if (m_Query.Length != 0) m_Wheel.Cancel();
                }
            }
            finally
            {
                if (generation == m_Generation) m_Loading = false;
            }
        }

        private void Move(PointerMoveEvent evt)
        {
            if (evt.pointerId != m_Pointer) return;
            if (!m_Tracking) m_Drag = (Vector2)evt.localPosition - m_Origin;
            evt.StopPropagation();
        }

        private void Up(PointerUpEvent evt)
        {
            if (evt.pointerId != m_Pointer) return;
            evt.StopPropagation();
            if (m_Trigger() == Trigger.Pointer) Finish(true);
        }

        private void Cancelled(PointerCancelEvent evt)
        {
            if (evt.pointerId == m_Pointer) Cancel();
        }

        private void Lost(PointerCaptureOutEvent evt)
        {
            if (evt.pointerId == m_Pointer && m_Trigger() == Trigger.Pointer) Cancel();
        }

        internal void Tick(Vector3 point, Quaternion rotation, Vector2? motion, Vector2 stick)
        {
            if (m_Search != null)
            {
                if (m_Search.status == TouchScreenKeyboard.Status.Visible) return;
                if (m_Search.status == TouchScreenKeyboard.Status.Done)
                {
                    m_Query = (m_Search.text ?? "").Trim();
                    if (m_Query.Length > 64) m_Query = m_Query.Substring(0, 64);
                    m_Refresh = m_Query.Length == 0;
                    m_Notify(m_Refresh ? "All sounds · Hold to refresh" : "Hold to browse “" + m_Query + "”");
                }
                m_Search = null;
            }
            if (!held) return;
            switch (m_Trigger())
            {
                case Trigger.Lost: Cancel(); return;
                case Trigger.Releasing: return;
                case Trigger.Released: Finish(true); return;
            }
            if (motion.HasValue)
            {
                m_Tracking = true;
                m_Drag = motion.Value;
            }
            if (elapsed < .18f) return;
            if (!m_Open)
            {
                m_Open = true;
                m_View ??= m_CreateView();
                m_View.Place(point, rotation);
            }
            var before = m_Wheel.current;
            m_Wheel.Drag(m_Drag.x, m_Drag.y, elapsed);
            m_Wheel.Stick(stick.x, stick.y, elapsed);
            if (before != m_Wheel.current)
            {
                StopPreview();
                m_Status = null;
            }
            var item = m_Wheel.current;
            if (item == null) return;
            var audition = m_Wheel.Preview(elapsed);
            if (audition != null)
            {
                m_Sounding = true;
                m_PreviewTask = Queue(m_PreviewTask, audition, ++m_PreviewGeneration);
            }
            string action = !item.available ? item.hint : m_Wheel.changed
                ? (item.source == "Ableton" || item.source == "Quick" ? "Release to swap in Live" : "Release for solo")
                : m_Loading ? "Loading library…" : "Tap icon to search";
            m_View.Draw(m_Wheel, (m_Status ?? action) + "\nLeft/right sound · Up/down source");
        }

        private async Task Queue(Task prior, WheelItem item, int generation)
        {
            await prior;
            if (item != null && generation != m_PreviewGeneration) return;
            try { await m_Preview(item); }
            catch (Exception)
            {
                if (item != null && generation == m_PreviewGeneration) m_Status = "Preview unavailable";
            }
        }

        private void StopPreview()
        {
            if (!m_Sounding) return;
            m_Sounding = false;
            m_PreviewTask = Queue(m_PreviewTask, null, ++m_PreviewGeneration);
        }

        internal void Cancel()
        {
            if (held) Finish(false);
        }

        private async void Finish(bool release)
        {
            if (!held) return;
            int generation = ++m_Generation;
            int pointer = m_Pointer;
            m_Pointer = -1;
            m_Button.ReleasePointer(pointer);
            StopPreview();
            m_View?.Hide();
            if (!release)
            {
                m_Wheel.Cancel();
                return;
            }
            if (!m_Open)
            {
                if (elapsed < .18f && m_Drag.sqrMagnitude < 18 * 18)
                {
                    if (TouchScreenKeyboard.isSupported)
                        m_Search = TouchScreenKeyboard.Open(m_Query, TouchScreenKeyboardType.Default,
                            false, false, false, false, "Search sounds · Clear to refresh", 64);
                    else
                    {
                        m_Refresh = true;
                        m_Notify("Hold to browse · Up/down changes source");
                    }
                }
                return;
            }
            var choice = m_Wheel.Release(elapsed);
            if (choice == null) return;
            m_Saving = true;
            try
            {
                await m_PreviewTask;
                if (!m_Disposed && generation == m_Generation) await m_Apply(choice);
            }
            catch (Exception e)
            {
                if (!m_Disposed)
                {
                    m_Refresh = true;
                    m_Notify(e.Message);
                }
            }
            finally { m_Saving = false; }
        }

        /// <summary>Stop outstanding auditions and detach input when a track is replaced.</summary>
        public void Dispose()
        {
            if (m_Disposed) return;
            m_Disposed = true;
            Cancel();
            if (m_Search != null) m_Search.active = false;
            m_Button.UnregisterCallback<PointerDownEvent>(Down);
            m_Button.UnregisterCallback<PointerMoveEvent>(Move);
            m_Button.UnregisterCallback<PointerUpEvent>(Up);
            m_Button.UnregisterCallback<PointerCancelEvent>(Cancelled);
            m_Button.UnregisterCallback<PointerCaptureOutEvent>(Lost);
            m_View?.Dispose();
        }
    }
}
