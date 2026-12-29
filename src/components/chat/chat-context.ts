'use client';

import { createContext, useContext } from 'react';

export type ChatControls = {
  available: boolean | null;
  expanded: boolean;
  panelId: string;
  storedConversationId: string | null;
  show: (button: HTMLButtonElement, fromQuote: boolean) => void;
  setProductPanelOpen: (open: boolean) => void;
};

export const ChatControlsContext = createContext<ChatControls | null>(null);

export function useChatControls(): ChatControls | null {
  return useContext(ChatControlsContext);
}
