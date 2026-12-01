import {
  RecoveryCompleteDTOSchema,
  RecoveryEnrollDTOSchema,
  RecoveryStateDTOSchema,
  type RecoveryConfirmRequest,
  type RecoveryStartRequest,
} from '@/lib/contracts';
import { requestApi } from './api';
import type { ClientLocale } from './api-errors';

type RecoveryRequestOptions = { signal: AbortSignal; locale: ClientLocale };

const RECOVERY_API = '/api/auth-admin/recovery';
const options = { method: 'POST', audience: 'recovery' } as const;

export function startRecovery(body: RecoveryStartRequest, request: RecoveryRequestOptions) {
  return requestApi({
    ...options, ...request, path: `${RECOVERY_API}/start`, body,
    schema: RecoveryStateDTOSchema,
  });
}

export function enrollRecovery(request: RecoveryRequestOptions) {
  return requestApi({
    ...options, ...request, path: `${RECOVERY_API}/enroll`, body: {},
    schema: RecoveryEnrollDTOSchema,
  });
}

export function confirmRecovery(body: RecoveryConfirmRequest, request: RecoveryRequestOptions) {
  return requestApi({
    ...options, ...request, path: `${RECOVERY_API}/confirm`, body,
    schema: RecoveryCompleteDTOSchema,
  });
}
