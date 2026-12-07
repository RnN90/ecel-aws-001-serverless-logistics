import { ApiError, type Failure } from '../api'
import { Alert, Button } from './index'

const MESSAGES: Record<Failure, string> = {
  invalid: 'A API recusou os dados enviados.',
  session: 'Sua sessão expirou. Entre novamente para continuar.',
  forbidden: 'Sua identidade não tem permissão para esta operação.',
  not_found: 'Remessa não encontrada. Se ela acabou de ser enviada, o processamento pode não ter terminado.',
  throttled: 'Muitas requisições em pouco tempo. Aguarde alguns segundos e tente de novo.',
  unavailable: 'Serviço indisponível no momento. Tente de novo em instantes.',
}

const CODES: Record<string, string> = {
  invalid_shipment_id:
    'Identificador inválido. Use de 1 a 64 letras sem acento, números, hífen ou sublinhado, começando por letra ou número.',
  invalid_token: 'Esta página da listagem não é mais válida. Volte ao início.',
}

export const toApiError = (error: unknown) =>
  error instanceof ApiError ? error : new ApiError('unavailable')

export function ErrorAlert(props: { error: ApiError; onRetry?: () => void; onSignIn: () => void }) {
  const { error, onRetry, onSignIn } = props
  return (
    <Alert tone="danger" className="flex flex-wrap items-center justify-between gap-3">
      <span>{(error.code && CODES[error.code]) || MESSAGES[error.kind]}</span>
      {error.kind === 'session' ? (
        <Button variant="outline" onClick={onSignIn}>
          Entrar novamente
        </Button>
      ) : (
        onRetry && (
          <Button variant="outline" onClick={onRetry}>
            Tentar de novo
          </Button>
        )
      )}
    </Alert>
  )
}
