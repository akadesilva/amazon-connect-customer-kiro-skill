# Sub-skill: foundation

Generate the **foundation layer** CloudFormation for an Amazon Connect contact center:
instance (usually referenced), hours of operation, queues, routing profiles, security
profiles, quick connects. This is **Sprint 0** — the substrate every flow and AI agent
references. Load `shared-foundation-dependency-and-associations.md` alongside this.

## When this runs

- Sprint 0 of a new contact center, or
- Adding a new team (queue + routing profile) to an existing one.

## Inputs to confirm

1. **Instance** — existing (reference its ARN) or create new? Prefer **referencing an existing
   instance** by ARN; instance creation has setup constraints (telephony, identity management).
2. **Teams / queues** — names, and the hours each uses.
3. **Hours of operation** — schedule + time zone.
4. **Channels** — voice / chat / task (drives routing-profile `MediaConcurrencies`).
5. **Security profiles** — agent permission sets.

## Verified resource schemas (required props)

> From the CloudFormation Template Reference (2026). `InstanceArn` everywhere is the
> instance **ARN**. All these resources update with **No interruption** except where noted.

- **`AWS::Connect::HoursOfOperation`** — required: `Config` (array of `HoursOfOperationConfig`),
  `InstanceArn`, `Name`, `TimeZone`. `GetAtt` → `HoursOfOperationArn`.
- **`AWS::Connect::Queue`** — required: `HoursOfOperationArn`, `InstanceArn`, `Name`.
  Optional: `Description`, `MaxContacts`, `OutboundCallerConfig`. `GetAtt` → `QueueArn`.
- **`AWS::Connect::RoutingProfile`** — required: `DefaultOutboundQueueArn`, `Description`,
  `InstanceArn`, `MediaConcurrencies`, `Name`. Optional: `QueueConfigs` (needed for inbound),
  `AgentAvailabilityTimer` (`TIME_SINCE_LAST_ACTIVITY|TIME_SINCE_LAST_INBOUND`).
- **`AWS::Connect::SecurityProfile`** — required: `InstanceArn`, `SecurityProfileName`.
  Optional: `Permissions` (array of permission strings), `Description`, etc.
- **`AWS::Connect::QuickConnect`** — see CFN reference (optional in v1).

> Confirm sub-property shapes (`HoursOfOperationConfig`, `MediaConcurrency`,
> `RoutingProfileQueueConfig`) against the CFN reference before finalizing — they have nested
> required fields.

## Build order within the layer

`HoursOfOperation` → `Queue` (needs `HoursOfOperationArn`) → `RoutingProfile` (needs
`DefaultOutboundQueueArn` + `MediaConcurrencies`). `SecurityProfile` is independent. Use
`Fn::GetAtt`/`Ref` so CFN orders them; never hard-code child ARNs.

## Worked example — minimal foundation (parameterized for reuse)

```yaml
AWSTemplateFormatVersion: "2010-09-09"
Description: Connect foundation - billing team
Parameters:
  InstanceArn:
    Type: String
    Description: ARN of the existing Amazon Connect instance.
  Environment:
    Type: String
    Default: prod
Resources:
  BusinessHours:
    Type: AWS::Connect::HoursOfOperation
    Properties:
      InstanceArn: !Ref InstanceArn
      Name: !Sub "business-hours-${Environment}"
      TimeZone: Australia/Sydney
      Config:
        - Day: MONDAY
          StartTime: { Hours: 9, Minutes: 0 }
          EndTime:   { Hours: 17, Minutes: 0 }
        - Day: TUESDAY
          StartTime: { Hours: 9, Minutes: 0 }
          EndTime:   { Hours: 17, Minutes: 0 }
      Tags:
        - { Key: created_by, Value: amazon-connect-skill }
        - { Key: environment, Value: !Ref Environment }

  BillingQueue:
    Type: AWS::Connect::Queue
    Properties:
      InstanceArn: !Ref InstanceArn
      Name: !Sub "billing-${Environment}"
      HoursOfOperationArn: !GetAtt BusinessHours.HoursOfOperationArn
      Description: Billing support queue
      Tags:
        - { Key: created_by, Value: amazon-connect-skill }

  BillingRoutingProfile:
    Type: AWS::Connect::RoutingProfile
    Properties:
      InstanceArn: !Ref InstanceArn
      Name: !Sub "billing-rp-${Environment}"
      Description: Routing profile for billing agents
      DefaultOutboundQueueArn: !GetAtt BillingQueue.QueueArn
      MediaConcurrencies:
        - { Channel: VOICE, Concurrency: 1 }
        - { Channel: CHAT,  Concurrency: 3 }
      QueueConfigs:
        - Delay: 0
          Priority: 1
          QueueReference: { Channel: VOICE, QueueArn: !GetAtt BillingQueue.QueueArn }
        - Delay: 0
          Priority: 1
          QueueReference: { Channel: CHAT,  QueueArn: !GetAtt BillingQueue.QueueArn }

  AgentSecurityProfile:
    Type: AWS::Connect::SecurityProfile
    Properties:
      InstanceArn: !Ref InstanceArn
      SecurityProfileName: !Sub "billing-agent-${Environment}"
      Description: Billing agent permissions

Outputs:
  BillingQueueArn:
    Value: !GetAtt BillingQueue.QueueArn
    Export: { Name: !Sub "${AWS::StackName}-BillingQueueArn" }
  BusinessHoursArn:
    Value: !GetAtt BusinessHours.HoursOfOperationArn
    Export: { Name: !Sub "${AWS::StackName}-BusinessHoursArn" }
```

> **Deploy-verified:** the `HoursOfOperationConfig` (`Day`/`StartTime`/`EndTime`) and `Queue`
> shapes above created cleanly in a sandbox (CREATE_COMPLETE). The `MediaConcurrency` /
> `RoutingProfileQueueConfig` shapes follow the documented sub-properties but are **cfn-lint-only**
> so far — run a sandbox deploy as the gate.

## Cross-stack exports

Export the ARNs other layers consume (queue ARN for flows, instance ARN if created here). The
flows and ai-agents layers `Fn::ImportValue` these — keeps features composing on the committed
foundation rather than redeclaring.

> When the AI layer is split into its own stacks that consume the **instance ARN** exported
> here, deploy them in the strict linear order **foundation → Wisdom → Lex → Connect-flows**,
> and keep the singleton `WISDOM_ASSISTANT` association in exactly one stack. Attempting a
> non-linear split creates a cross-stack reference cycle CFN cannot express — see the
> stack-topology section of `shared-foundation-dependency-and-associations.md`.

## Pitfalls (verified)

- `Queue` requires an **hours-of-operation ARN** — create hours first; reference via `GetAtt`.
- `RoutingProfile` requires `MediaConcurrencies` **and** a `DefaultOutboundQueueArn` — omitting
  either fails.
- Reference resources by **ARN attributes** (`QueueArn`, `HoursOfOperationArn`), not names.
- `InstanceArn` is an ARN, not the instance ID.
- Prefer referencing an existing instance; creating `AWS::Connect::Instance` has telephony /
  identity-management constraints — verify its schema before generating one.

## Definition of done

cfn-lint passes; ARNs are referenced not hard-coded; resources are parameterized for reuse;
the consumed ARNs are exported for the flows/ai layers.
