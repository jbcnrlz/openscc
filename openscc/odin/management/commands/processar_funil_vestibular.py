from django.core.management.base import BaseCommand

from odin.funil_vestibular import MotorFunilVestibular


class Command(BaseCommand):
    help = (
        'Executa a rotina do funil de candidatos do vestibular: lembretes, encerramento '
        'de quem não pagou no prazo e envio das mensagens pendentes. Agende para rodar a cada hora.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--sem-envio',
            action='store_true',
            help='Apenas agenda as mensagens e atualiza o funil, sem enviar nada (simulação).',
        )
        parser.add_argument(
            '--instalar-mensagens-padrao',
            action='store_true',
            help='(Re)cria a régua padrão de mensagens que ainda não existir no banco.',
        )

    def handle(self, *args, **options):
        motor = MotorFunilVestibular()

        if options['instalar_mensagens_padrao']:
            criadas = motor.instalar_mensagens_padrao(forcar=True)
            self.stdout.write(self.style.SUCCESS(f'{criadas} mensagens padrão instaladas.'))

        resumo = motor.processar(enviar=not options['sem_envio'])

        self.stdout.write(self.style.SUCCESS('Funil do vestibular processado:'))
        for chave, valor in resumo.items():
            self.stdout.write(f'  - {chave.replace("_", " ").capitalize()}: {valor}')
