from django.db import models
import uuid

class Zone(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True, db_index=True)

    def __str__(self):
        return self.name
    
class Estate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable= False)
    zone = models.ForeignKey(Zone, on_delete=models.PROTECT, related_name = 'estates' )
    name=models.CharField(max_length=100, db_index=True)

    class Meta:
        unique_together = ('zone', 'name')
        
    def __str__(self):
        return f"{self.name} ({self.zone.name})"
    
class Block(models.Model):
    id = models.UUIDField(primary_key=True, default = uuid.uuid4, editable =False)
    estate = models.ForeignKey(Estate, on_delete=models.CASCADE, related_name='blocks')
    name = models.CharField(max_length=50)

    class Meta:
        unique_together = ('estate', 'name')
    
    def __str__(self):
        return f"{self.estate.name} - {self.name}"
    
class HouseUnit(models.Model):
    class Status(models.TextChoices):
        VACANT = 'VACANT', 'Vacant'
        OCCUPIED = 'OCCUPIED', 'Occupied'

    id = models.UUIDField(primary_key=True, default= uuid.uuid4, editable= False)
    estate = models.ForeignKey(Estate, on_delete=models.PROTECT, related_name='houses')
    block = models.ForeignKey(Block, on_delete=models.SET_NULL, null=True, blank=True, related_name='houses')
    house_number = models.CharField(max_length=50, db_index=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.VACANT, db_index=True)
    mpesa_account_reference = models.CharField(max_length=50, unique=True, db_index=True)
    service_charge = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        block_str = f"- {self.block.name}" if self.block else ""
        return f"{self.estate.name}{block_str} - Unit {self.house_number}"