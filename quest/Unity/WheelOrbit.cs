using System;
using UnityEngine;
using UnityEngine.UIElements;
using XRC.Toolkit.Core.UI;
using Object = UnityEngine.Object;

namespace KeysCopilot.Midi.UI
{
    /// <summary>Reuses five themed world-space cards around a fixed point for one captured hold.</summary>
    internal sealed class WheelOrbit : IDisposable
    {
        private sealed class Card
        {
            internal UIDocument document;
            internal PanelSettings settings;
            internal Label caption;
            internal Label title;
            internal Label detail;
            internal Image icon;
            internal WheelItem shown;
        }

        private readonly GameObject m_Anchor;
        private readonly Card[] m_Cards = new Card[5];
        private readonly Func<string, VectorImage> m_Icon;

        internal WheelOrbit(PanelSettings settings, StyleSheet theme, Func<string, VectorImage> icon)
        {
            m_Anchor = new GameObject("Sound wheel");
            m_Icon = icon;
            for (int i = 0; i < m_Cards.Length; i++)
            {
                bool front = i == 2;
                var card = m_Cards[i] = new Card();
                var go = new GameObject("Sound " + (i + 1));
                go.SetActive(false);
                go.transform.SetParent(m_Anchor.transform, false);
                var doc = card.document = go.AddComponent<UIDocument>();
                doc.panelSettings = settings;
                card.settings = PanelUtility.UseOwnPanelSettings(doc);
                doc.worldSpaceSizeMode = UIDocument.WorldSpaceSizeMode.Fixed;
                doc.worldSpaceSize = front ? new Vector2(224, 176) : new Vector2(124, 112);
                doc.pivot = Pivot.Center;
                go.SetActive(true);
                var root = doc.rootVisualElement;
                root.pickingMode = PickingMode.Ignore;
                if (theme != null) root.styleSheets.Add(theme);
                var surface = new VisualElement { pickingMode = PickingMode.Ignore };
                surface.AddToClassList("xrc-card");
                if (front) surface.AddToClassList("instrument-current");
                surface.style.alignItems = Align.Center;
                surface.style.justifyContent = Justify.Center;
                surface.style.width = Length.Percent(100);
                surface.style.height = Length.Percent(100);
                root.Add(surface);
                if (front) card.caption = Text(surface, "xrc-caption");
                card.icon = new Image { pickingMode = PickingMode.Ignore };
                card.icon.style.width = card.icon.style.height = front ? 38 : 32;
                surface.Add(card.icon);
                card.title = Text(surface, front ? "xrc-text--section" : "xrc-caption");
                if (front) card.detail = Text(surface, "xrc-caption");
            }
            Hide();
        }

        private static Label Text(VisualElement parent, string style)
        {
            var label = new Label { pickingMode = PickingMode.Ignore };
            label.AddToClassList(style);
            label.style.whiteSpace = WhiteSpace.Normal;
            label.style.unityTextAlign = TextAnchor.MiddleCenter;
            label.style.maxWidth = Length.Percent(100);
            parent.Add(label);
            return label;
        }

        internal void Place(Vector3 point, Quaternion rotation)
        {
            m_Anchor.transform.SetPositionAndRotation(point + rotation * new Vector3(0, .13f, -.12f), rotation);
        }

        internal void Draw(SoundWheel wheel, string status)
        {
            for (int offset = -2; offset <= 2; offset++)
            {
                var card = m_Cards[offset + 2];
                var item = wheel.At(offset);
                bool front = offset == 0;
                var root = card.document.rootVisualElement;
                root.style.display = item == null ? DisplayStyle.None : DisplayStyle.Flex;
                if (item == null) continue;
                if (card.shown != item)
                {
                    card.shown = item;
                    card.title.text = ShortName(item.name, front ? 32 : 18);
                    card.icon.vectorImage = m_Icon(item.name);
                }
                if (front)
                {
                    card.caption.text = item.source + "   " + (wheel.index + 1) + " / " + wheel.count;
                    card.detail.text = status;
                }

                float angle = (offset - wheel.fraction) * 72 * Mathf.Deg2Rad;
                float facing = .5f + .5f * Mathf.Cos(angle);
                var tr = card.document.transform;
                tr.localPosition = new Vector3(.205f * Mathf.Sin(angle), .16f * (1 - facing), -.095f * facing);
                tr.localScale = Vector3.one * (front ? 1f : .63f + .18f * facing);
                root.style.opacity = front ? 1 : .22f + .68f * facing;
                var box = card.document.GetComponent<BoxCollider>();
                if (box != null) box.enabled = false;
            }
        }

        private static string ShortName(string text, int limit)
        {
            if (text.Length <= limit) return text;
            if (char.IsHighSurrogate(text[limit - 1])) limit--;
            return text.Substring(0, limit).TrimEnd() + "…";
        }

        internal void Hide()
        {
            foreach (var card in m_Cards)
                if (card.document != null && card.document.rootVisualElement != null)
                    card.document.rootVisualElement.style.display = DisplayStyle.None;
        }

        /// <summary>Release the temporary documents and their cloned panel settings.</summary>
        public void Dispose()
        {
            Object.Destroy(m_Anchor);
            foreach (var card in m_Cards)
                if (card.settings != null) Object.Destroy(card.settings);
        }
    }
}
